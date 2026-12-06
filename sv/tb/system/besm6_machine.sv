// besm6_machine -- top level: CPU + external extracode machine wrapper.
//
// The CPU (`besm6_core`) contains no math/print/media or system-service
// semantics.  It publishes the clean ext_req/opcode/ea/m14/a bus; this top
// level connects that bus to `besm6_xc_wrapper`, and multiplexes the CPU and
// wrapper memory ports onto one external 32K x 48 memory port.
//
// External memory, character output and the device-side media image port are
// board-level ports of this module.  The testbench supplies `besm6_ram`; no
// DRAM RAS/CAS, refresh or arbitration is modelled here.  There are no host
// calls and no guest-OS substitute.
`ifndef BESM6_MACHINE_SV
`define BESM6_MACHINE_SV

module besm6_machine (
  input  logic        clk,
  input  logic        rst,

  // Bootstrap K/H load and CPU environment.
  input  logic        boot_load_i,
  input  logic [14:0] boot_k_i,
  input  logic        boot_h_i,
  input  logic        clear_i,
  input  logic        privileged_i,
  input  logic        phase_fetch_i,
  input  logic        fetch_valid_i,
  input  logic [47:0] fetch_data_i,
  input  logic        fault_i,
  input  logic        completion_held_i,
  // Legacy diagnostic *67 continuation port.  E67 now latches xfer from the
  // debug word and PreviousDebugAbort is owned by the CPU, so this input is
  // retained only for old harness compatibility and is not used.
  input  logic [14:0] debug_cont_i = 15'd0,

  // External memory port (CPU operand/store and service memory multiplexed).
  output logic        mem_req_o,
  output logic        mem_write_o,
  output logic [14:0] mem_addr_o,
  output logic [47:0] mem_wdata_o,
  input  logic        mem_ready_i,
  input  logic [47:0] mem_rdata_i,
  output logic [14:0] fetch_addr_o,

  // GOST character stream from *64 and *71.
  output logic [7:0]  char_o,
  output logic        char_we_o,
  // Optional hosted E64 lifecycle; leave at defaults for legacy per-call
  // behaviour.  A deferred finish is requested only when the wrapper is idle.
  input  logic        print_deferred_i = 1'b0,
  input  logic        print_finish_now_i = 1'b0,
  output logic        print_finished_o,

  // Media attachment configuration (not guest-visible).
  input  logic        media_config_we_i,
  input  logic [5:0]  media_unit_i,
  input  logic [47:0] media_tape_id_i,
  input  logic        media_present_i,
  input  logic        media_writable_i,

  // External volume catalog for E57 ASSIGN (one-cycle query handshake).
  output logic        volume_query_req_o,
  output logic [1:0]  volume_query_index_o,
  input  logic        volume_query_ack_i = 1'b0,
  input  logic [47:0] volume_query_id_i = 48'd0,
  input  logic        volume_query_present_i = 1'b0,
  input  logic        volume_query_writable_i = 1'b0,
  output logic [1:0]  volume_attach_index_o,
  output logic [5:0]  volume_attach_unit_o,
  output logic        volume_attach_writable_o,

  // External E57 file catalog (simulation/board media controller).
  output logic        file_req_o,
  output logic [1:0]  file_op_o,
  output logic [47:0] file_disc_o,
  output logic [47:0] file_name_o,
  output logic [5:0]  file_unit_o,
  output logic [28:0] file_index_o,
  output logic [13:0] file_zones_o,
  output logic        file_write_o,
  input  logic        file_ack_i = 1'b0,
  input  logic [28:0] file_offset_i = 29'd0,
  input  logic [5:0]  file_error_i = 6'd0,
  input  logic [1:0]  file_slot_i = 2'd0,
  input  logic        file_slot_valid_i = 1'b0,
  input  logic [8:0]  file_slot_zones_i = 9'd288,
  output logic        release_pulse_o,
  output logic [47:0] release_mask_o,
  output logic        attach_pulse_o,
  output logic [47:0] attach_mask_o,
  output logic [5:0]  attach_unit_o,
  output logic [1:0]  attach_slot_o,
  output logic        attach_writable_o,
  output logic [1:0]  attach_kind_o,
  output logic        attach_zero_o,

  // External media image memory (not guest-visible).
  output logic        media_mem_rd_req_o,
  output logic [20:0] media_mem_rd_addr_o,
  input  logic        media_mem_rd_ready_i,
  input  logic [47:0] media_mem_rd_rdata_i,
  input  logic        media_mem_rd_error_i,
  output logic        media_mem_wr_req_o,
  output logic [20:0] media_mem_wr_addr_o,
  output logic [47:0] media_mem_wr_wdata_o,
  input  logic        media_mem_wr_ready_i,
  input  logic        media_mem_wr_error_i,

  // Observable machine state.
  output logic        halted_o,
  output logic        trap_o,
  output logic        unsupported_o,
  output logic        xc_unsupported_o,
  output logic        xc_busy_o,
  output logic        ext_req_o,
  output logic [63:0] retired_o,
  output logic [6:0]  opcode_o,
  output logic [1:0]  stage_o,
  output logic [47:0] a_o,
  output logic [47:0] y_o,
  output logic [5:0]  r_o,
  output logic [14:0] k_o,
  output logic        h_o,
  output logic [14:0] c_o,
  output logic        c_active_o,
  output logic [14:0] ea_o,
  output logic [14:0] effective_addr_o,
  // Debug-watch observation (C# ProcessorDebugWatch state).
  output logic [14:0] dbg_prev_abort_o,
  output logic        dbg_fetch_armed_o,
  output logic        dbg_mem_armed_o,
  output logic [1:0]  dbg_mode_o,
  output logic [14:0] dbg_watch_addr_o,
  output logic        dbg_hit_o,
  output logic [14:0] dbg_hit_cont_o,
  output logic [224:0] m_flat_o
);

  // CPU <-> external memory.
  logic        cpu_mem_req;
  logic        cpu_mem_write;
  logic [14:0] cpu_mem_addr;
  logic [47:0] cpu_mem_wdata;
  logic        cpu_mem_ready;

  // Wrapper <-> external memory.
  logic        xc_mem_req;
  logic        xc_mem_write;
  logic [14:0] xc_mem_addr;
  logic [47:0] xc_mem_wdata;
  logic        xc_mem_ready;

  // CPU extracode bus.
  logic        ext_req;
  logic [6:0]  ext_opcode;
  logic [14:0] ext_ea;
  logic [14:0] ext_m14;
  logic [47:0] ext_a_abi;
  logic        ext_done;
  logic [47:0] ext_a_result;
  logic        ext_a_we;
  logic [5:0]  ext_r_result;
  logic        ext_r_we;
  logic        ext_halt;
  logic        ext_trap;
  logic        ext_unsup;
  logic        cpu_ext_busy;
  logic        dbg_arm_valid;
  logic [14:0] dbg_arm_xfer;
  logic        dbg_arm_print;
  logic [1:0]  dbg_arm_mode;
  logic [14:0] dbg_arm_watch;
  logic [14:0] dbg_arm_cont;
  logic [14:0] ext_return_k;
  logic        ext_return_h;
  // E75(16) arithmetic-intercept request: wrapper completion pulse -> CPU.
  logic        xc_intercept_set;

  // The wrapper has priority: the CPU is held in IZOP during a service and
  // does not issue operands/stores at the same time, but the explicit mux
  // avoids two functional drivers of one simple memory port.
  assign mem_req_o   = xc_mem_req | cpu_mem_req;
  assign mem_write_o = xc_mem_req ? xc_mem_write : cpu_mem_write;
  assign mem_addr_o  = xc_mem_req ? xc_mem_addr  : cpu_mem_addr;
  assign mem_wdata_o = xc_mem_req ? xc_mem_wdata : cpu_mem_wdata;

  assign cpu_mem_ready = mem_ready_i && !xc_mem_req;
  assign xc_mem_ready  = mem_ready_i &&  xc_mem_req;

`ifdef BESM6_PIPE_CORE
  // M4b2a pipeline selection.  The real machine predates besm6_cpu_top and
  // talks to the old core handshake (phase_fetch/fetch_valid/fault); adapt the
  // frozen clean boundary onto exactly those signals.  The golden branch below
  // is left byte-for-byte unchanged and remains the default.
  /* verilator lint_off PINCONNECTEMPTY */
  besm6_cpu_top_pipe u_cpu (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .privileged_i(privileged_i),
    .boot_load_i(boot_load_i),
    .boot_k_i(boot_k_i),
    .boot_h_i(boot_h_i),
    .fetch_addr_o(fetch_addr_o),
    .fetch_req_o(),
    .fetch_ready_i(fetch_valid_i && phase_fetch_i),
    .fetch_data_i(fetch_data_i),
    .fetch_error_i(fault_i),
    .mem_req_o(cpu_mem_req),
    .mem_write_o(cpu_mem_write),
    .mem_addr_o(cpu_mem_addr),
    .mem_wdata_o(cpu_mem_wdata),
    .mem_be_o(),
    .mem_size_o(),
    .mem_ready_i(cpu_mem_ready),
    .mem_rdata_i(mem_rdata_i),
    .mem_error_i(1'b0),
    .xc_req_o(ext_req),
    .xc_opcode_o(ext_opcode),
    .xc_ea_o(ext_ea),
    .xc_m14_o(ext_m14),
    .xc_a_o(ext_a_abi),
    .xc_r_o(),
    .xc_return_k_o(ext_return_k),
    .xc_return_h_o(ext_return_h),
    .xc_supervisor_o(),
    .xc_privileged_o(),
    .xc_done_i(ext_done),
    .xc_a_i(ext_a_result),
    .xc_a_we_i(ext_a_we),
    .xc_r_i(ext_r_result),
    .xc_r_we_i(ext_r_we),
    .xc_halt_i(ext_halt),
    .xc_trap_i(ext_trap),
    .xc_unsupported_i(ext_unsup),
    .xc_vector_i(1'b0),
    .xc_intercept_set_i(xc_intercept_set),
    .irq_i(1'b0),
    .irq_vector_i(9'd0),
    .irq_ack_o(),
    .irq_return_k_o(),
    .irq_return_h_o(),
    .irq_supervisor_o(),
    .sup_mode_o(),
    .sup_saved_flags_o(),
    .sup_m26_o(),
    .sup_m27_o(),
    .sup_status_o(),
    .sup_ret_o(),
    .dbg_arm_valid_i(dbg_arm_valid),
    .dbg_arm_xfer_i(dbg_arm_xfer),
    .dbg_arm_mode_i(dbg_arm_mode),
    .dbg_arm_watch_i(dbg_arm_watch),
    .dbg_arm_cont_i(dbg_arm_cont),
    .dbg_prev_abort_o(dbg_prev_abort_o),
    .dbg_fetch_armed_o(dbg_fetch_armed_o),
    .dbg_mem_armed_o(dbg_mem_armed_o),
    .dbg_mode_o(dbg_mode_o),
    .dbg_watch_addr_o(dbg_watch_addr_o),
    .dbg_hit_o(dbg_hit_o),
    .dbg_hit_cont_o(dbg_hit_cont_o),
    .commit_o(),
    .halt_o(halted_o),
    .trap_o(trap_o),
    .unsupported_o(unsupported_o),
    .valid_o(),
    .hold_o(),
    .retired_o(retired_o),
    .opcode_o(opcode_o),
    .stage_o(stage_o),
    .a_o(a_o),
    .y_o(y_o),
    .r_o(r_o),
    .k_o(k_o),
    .h_o(h_o),
    .c_o(c_o),
    .c_active_o(c_active_o),
    .ea_o(ea_o),
    .effective_addr_o(effective_addr_o),
    .m_flat_o(m_flat_o)
  );
  /* verilator lint_on PINCONNECTEMPTY */

  // Compatibility alias: the golden core exposes the same req bit on both
  // ext_req_o and extracode_req_o.  The pipeline boundary publishes only the
  // clean xc_req_o, so mirror it onto the legacy machine output.
  assign ext_req_o = ext_req;
`else
  besm6_core u_core (
    .clk(clk),
    .rst(rst),
    .boot_load_i(boot_load_i),
    .boot_k_i(boot_k_i),
    .boot_h_i(boot_h_i),
    .clear_i(clear_i),
    .privileged_i(privileged_i),
    .phase_fetch_i(phase_fetch_i),
    .fetch_valid_i(fetch_valid_i),
    .fetch_data_i(fetch_data_i),
    .fault_i(fault_i),
    .completion_held_i(completion_held_i),
    .ext_mem_ready_i(cpu_mem_ready),
    .ext_mem_rdata_i(mem_rdata_i),
    .mem_req_o(cpu_mem_req),
    .mem_write_o(cpu_mem_write),
    .mem_addr_o(cpu_mem_addr),
    .mem_wdata_o(cpu_mem_wdata),
    .ext_req_o(ext_req),
    .ext_opcode_o(ext_opcode),
    .ext_ea_o(ext_ea),
    .ext_m14_o(ext_m14),
    .ext_a_o(ext_a_abi),
    .ext_done_i(ext_done),
    .ext_a_i(ext_a_result),
    .ext_a_we_i(ext_a_we),
    .ext_r_i(ext_r_result),
    .ext_r_we_i(ext_r_we),
    .ext_halt_i(ext_halt),
    .ext_trap_i(ext_trap),
    .xc_intercept_set_i(xc_intercept_set),
    .ext_vector_i(1'b0),
    .ext_return_k_o(ext_return_k),
    .ext_return_h_o(ext_return_h),
    .dbg_arm_valid_i(dbg_arm_valid),
    .dbg_arm_xfer_i(dbg_arm_xfer),
    .dbg_arm_mode_i(dbg_arm_mode),
    .dbg_arm_watch_i(dbg_arm_watch),
    .dbg_arm_cont_i(dbg_arm_cont),
    .dbg_prev_abort_o(dbg_prev_abort_o),
    .dbg_fetch_armed_o(dbg_fetch_armed_o),
    .dbg_mem_armed_o(dbg_mem_armed_o),
    .dbg_mode_o(dbg_mode_o),
    .dbg_watch_addr_o(dbg_watch_addr_o),
    .dbg_hit_o(dbg_hit_o),
    .dbg_hit_cont_o(dbg_hit_cont_o),
    .ext_busy_o(cpu_ext_busy),
    .extracode_req_o(ext_req_o),
    .extracode_done_i(1'b0),
    .extracode_result_i(48'd0),
    .fetch_addr_o(fetch_addr_o),
    .opcode_o(opcode_o),
    .stage_o(stage_o),
    .unsupported_o(unsupported_o),
    .trap_o(trap_o),
    .halted_o(halted_o),
    .retired_o(retired_o),
    .a_o(a_o),
    .y_o(y_o),
    .r_o(r_o),
    .k_o(k_o),
    .h_o(h_o),
    .c_o(c_o),
    .c_active_o(c_active_o),
    .ea_o(ea_o),
    .effective_addr_o(effective_addr_o),
    .m_flat_o(m_flat_o)
  );
`endif

  besm6_xc_wrapper u_wrapper (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    // Hosted-service policy is fixed at this integration point.  These were
    // left to the wrapper's input-port defaults; Icarus applies those defaults
    // but Verilator ties unconnected inputs to 0, which selects the native
    // dispatch path and silently drops hosted *64/*71.  Drive the same values
    // explicitly so both simulators elaborate the same machine.
    .profile_hosted_i(1'b1),
    .profile_we_i(1'b0),
    .profile_hosted_rst_i(1'b1),
    .service_present_i({80{1'b1}}),
    .service_present_we_i(1'b0),
    .service_present_rst_i({80{1'b1}}),
    .xc_supervisor_i(1'b0),
    .xc_privileged_i(1'b0),
    .supervisor_ret_i(1'b0),
    .req_i(ext_req),
    .opcode_i(ext_opcode),
    .ea_i(ext_ea),
    .m14_i(ext_m14),
    .a_i(ext_a_abi),
    .r_i(r_o),
    .m_flat_i(m_flat_o),
    .dbg_arm_valid_o(dbg_arm_valid),
    .dbg_arm_xfer_o(dbg_arm_xfer),
    .dbg_arm_print_o(dbg_arm_print),
    .dbg_arm_mode_o(dbg_arm_mode),
    .dbg_arm_watch_o(dbg_arm_watch),
    .dbg_arm_cont_o(dbg_arm_cont),
    .dbg_k_i(ext_return_k),
    .dbg_h_i(ext_return_h),
    .done_o(ext_done),
    .a_o(ext_a_result),
    .a_we_o(ext_a_we),
    .r_o(ext_r_result),
    .r_we_o(ext_r_we),
    .halt_o(ext_halt),
    .trap_o(ext_trap),
    .unsupported_o(ext_unsup),
    .intercept_set_o(xc_intercept_set),
    .busy_o(xc_busy_o),
    .char_o(char_o),
    .char_we_o(char_we_o),
    .print_deferred_i(print_deferred_i),
    .print_finish_now_i(print_finish_now_i),
    .print_finished_o(print_finished_o),
    .mem_req_o(xc_mem_req),
    .mem_write_o(xc_mem_write),
    .mem_addr_o(xc_mem_addr),
    .mem_wdata_o(xc_mem_wdata),
    .mem_rdata_i(mem_rdata_i),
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
    // No *77 guest MMIO route exists at this top level.  The wrapper's port
    // defaults complete such a request immediately with error_i high; state
    // them explicitly for Verilator, which ties unconnected inputs to 0 and
    // would otherwise make an unsupported *77 look successful.
    .mmio_ready_i(1'b1),
    .mmio_rdata_i(48'd0),
    .mmio_error_i(1'b1)
  );

  // The wrapper's unsupported flag is observable at machine level because the
  // CPU ext bus has no separate unsupported input (it is raised as ext_trap).
  // Latch it so a trap remains diagnosable after the wrapper returns to IDLE.
  logic xc_unsup_q;
  always_ff @(posedge clk or posedge rst) begin
    if (rst || clear_i)
      xc_unsup_q <= 1'b0;
    else if (ext_unsup)
      xc_unsup_q <= 1'b1;
  end
  assign xc_unsupported_o = xc_unsup_q;

endmodule

`endif  // BESM6_MACHINE_SV
