// besm6_soc_full_top -- self-contained SoC with hosted services.
//
// This top closes the loop between the SoC slice and the external extracode
// machine:
//
//   besm6_soc_top     CPU + bus + memory controller + boot ROM + IRQ,
//                     supervisor and MMU status
//   besm6_xc_wrapper  external math/print/media services and the
//                     supervisor/service dispatch seam
//
// The CPU extracode request bus is routed to the wrapper, and the wrapper's
// result/terminal handshake is routed back to the CPU through the SoC top.
// The wrapper's guest-vector decision is fed back into the CPU vector input so
// native/supervisor routes are real CPU redirects, not a testbench stand-in.
//
// Hosted-service memory traffic leaves the wrapper on its single service port
// and enters the SoC as the bus service/DMA master:
//
//   service_req_i   = xc_mem_req
//   service_write_i = xc_mem_write
//   service_addr_i  = {9'd0, xc_mem_addr}   (bus address is 24-bit)
//   service_wdata_i = xc_mem_wdata
//   service_be_i    = 6'h3F                 (whole 48-bit BESM-6 word)
//   service_size_i  = 2'b00                 (size is metadata on this path)
//   xc_mem_rdata    = service_rdata_o
//   xc_mem_ready    = service_ready_o
//
// The bus arbitrates service traffic against CPU fetch/operand traffic and
// promotes a starved service master, so a long service call cannot deadlock
// behind continuous CPU traffic.
//
// All external memory, character output, media configuration, media image
// memory and CPU/boot/debug/observability ports remain on this top.  There is
// no host call, DPI, plusarg, guest-OS substitute or testbench service
// stand-in in this RTL, and no simulation task.
`ifndef BESM6_SOC_FULL_TOP_SV
`define BESM6_SOC_FULL_TOP_SV

module besm6_soc_full_top (
  input  logic        clk,
  input  logic        rst,

  // Machine/CPU control.
  input  logic        clear_i,
  input  logic        privileged_i,
  input  logic        boot_load_i,
  input  logic [14:0] boot_k_i,
  input  logic        boot_h_i,

  // Bootstrap ROM overlay/copy hooks.
  input  logic        boot_overlay_en_i,
  input  logic        boot_copy_start_i,
  output logic        boot_copy_busy_o,
  output logic        boot_copy_done_o,
  output logic [14:0] boot_reset_k_o,
  output logic        boot_reset_h_o,
  output logic        boot_ov_hit_o,
  output logic [47:0] boot_ov_rdata_o,

  // Refresh hook.
  input  logic        refresh_req_i,
  output logic        refresh_ack_o,

  // Single-port external SRAM (CPU, boot overlay and hosted services).
  output logic        sram_req_o,
  output logic        sram_write_o,
  output logic [14:0] sram_addr_o,
  output logic [47:0] sram_wdata_o,
  output logic [5:0]  sram_be_o,
  input  logic        sram_ready_i,
  input  logic [47:0] sram_rdata_i,
  input  logic        sram_error_i,

  // Memory-controller status hooks.
  input  logic        dram_refresh_busy_i,
  output logic [8:0]  page_index_o,
  output logic        page_fault_o,
  output logic        write_error_o,

  // Hosted-service policy.  The defaults preserve the wrapper's legacy
  // hosted/all-present configuration; a hosted request with a clear bitmap
  // bit traps instead of falling back to a guest handler.
  input  logic        profile_hosted_i = 1'b1,
  input  logic [79:0] service_present_i = {80{1'b1}},

  // Deferred print lifecycle (whole-run E64Finish at machine stop).
  input  logic        print_deferred_i = 1'b0,
  input  logic        print_finish_now_i = 1'b0,
  output logic        print_finished_o,

  // GOST character stream from *64 and *71.
  output logic [7:0]  char_o,
  output logic        char_we_o,

  // Media attachment configuration (not guest-visible).
  input  logic        media_config_we_i,
  input  logic [5:0]  media_unit_i,
  input  logic [47:0] media_tape_id_i,
  input  logic        media_present_i,
  input  logic        media_writable_i,

  // External media image memory.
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

  // IRQ controller CSR boundary.
  input  logic [7:0]  irq_src_i = 8'd0,
  input  logic [7:0]  irq_mask_i = 8'd0,
  input  logic [8:0]  irq_vector_base_i = 9'd0,
  output logic        irq_ack_o,
  output logic [7:0]  irq_pending_o,
  output logic [2:0]  irq_index_o,
  output logic        irq_valid_o,
  output logic [8:0]  irq_vector_o,
  output logic        irq_supervisor_o,
  output logic [14:0] irq_return_k_o,
  output logic        irq_return_h_o,

  // SoC supervisor status.
  output logic        sup_profile_hosted_o,
  output logic        sup_privileged_o,
  output logic        sup_saved_privileged_o,
  output logic        sup_xc_vector_valid_o,
  output logic [8:0]  sup_xc_vector_o,
  output logic        sup_service_select_o,
  output logic        sup_xc_trap_o,
  output logic [79:0] sup_service_present_o,
  output logic [2:0]  sup_fault_count_o,
  output logic        sup_fault_overflow_o,
  output logic [3:0]  sup_fault_last_code_o,

  // MMU CSR/status boundary (identity/bypass only on this slice).
  input  logic        mmu_bypass_i = 1'b1,
  input  logic        mmu_csr_we_i = 1'b0,
  input  logic [5:0]  mmu_csr_addr_i = 6'd0,
  input  logic [12:0] mmu_csr_wdata_i = 13'd0,
  input  logic        mmu_rom_en_i = 1'b0,
  input  logic [5:0]  mmu_rom_base_i = 6'd0,
  input  logic [5:0]  mmu_rom_end_i = 6'd0,
  output logic [14:0] mmu_paddr_o,
  output logic [23:0] mmu_sys_addr_o,
  output logic        mmu_fault_o,
  output logic [2:0]  mmu_fault_code_o,
  output logic        mmu_active_o,

  // E67 debug-watch observability.  The arm fields are decoded by the wrapper
  // from *67 and driven into the CPU-side owner; they are exported here for
  // machine-level observation (the same fields besm6_machine consumes).
  output logic        dbg_arm_valid_o,
  output logic [14:0] dbg_arm_xfer_o,
  output logic [1:0]  dbg_arm_mode_o,
  output logic [14:0] dbg_arm_watch_o,
  output logic [14:0] dbg_arm_cont_o,
  output logic        dbg_arm_print_o,
  output logic [14:0] dbg_prev_abort_o,
  output logic        dbg_fetch_armed_o,
  output logic        dbg_mem_armed_o,
  output logic [1:0]  dbg_mode_o,
  output logic [14:0] dbg_watch_addr_o,
  output logic        dbg_hit_o,
  output logic [14:0] dbg_hit_cont_o,

  // CPU extracode bus observability (the wrapper owns the response side).
  output logic        xc_req_o,
  output logic [6:0]  xc_opcode_o,
  output logic [14:0] xc_ea_o,
  output logic [14:0] xc_m14_o,
  output logic [47:0] xc_a_o,
  output logic [5:0]  xc_r_o,
  output logic [14:0] xc_return_k_o,
  output logic        xc_return_h_o,
  output logic        xc_supervisor_o,
  output logic        xc_privileged_o,
  output logic        xc_service_o,
  output logic        xc_vector_valid_o,
  output logic [8:0]  xc_vector_o,

  // Commit / terminal / architectural observability.
  output logic        commit_o,
  output logic        halt_o,
  output logic        trap_o,
  output logic        unsupported_o,
  output logic        valid_o,
  output logic        hold_o,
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
  output logic [224:0] m_flat_o
);
  // CPU -> wrapper extracode request bus.
  logic        xc_req;
  logic [6:0]  xc_opcode;
  logic [14:0] xc_ea;
  logic [14:0] xc_m14;
  logic [47:0] xc_a;
  logic [5:0]  xc_r;
  logic [14:0] xc_return_k;
  logic        xc_return_h;
  logic        xc_supervisor;
  logic        xc_privileged;

  // Wrapper -> CPU result/terminal handshake.
  logic        xc_done;
  logic [47:0] xc_a_result;
  logic        xc_a_we;
  logic [5:0]  xc_r_result;
  logic        xc_r_we;
  logic        xc_halt;
  logic        xc_trap;
  logic        xc_unsupported;
  logic        xc_vector;

  // Wrapper service memory port (drive the SoC bus service master).
  logic        xc_mem_req;
  logic        xc_mem_write;
  logic [14:0] xc_mem_addr;
  logic [47:0] xc_mem_wdata;
  logic [47:0] xc_mem_rdata;
  logic        xc_mem_ready;

  // Wrapper E67 debug-watch fields (the CPU side owns the watch state).
  logic        wr_dbg_arm_valid;
  logic [14:0] wr_dbg_arm_xfer;
  logic [1:0]  wr_dbg_arm_mode;
  logic [14:0] wr_dbg_arm_watch;
  logic [14:0] wr_dbg_arm_cont;

  // ---------------------------------------------------------------------
  // SoC slice: CPU, bus, memory controller, boot ROM, IRQ/supervisor/MMU.
  // ---------------------------------------------------------------------
  besm6_soc_top u_soc (
    .clk(clk),
    .rst(rst),

    .clear_i(clear_i),
    .privileged_i(privileged_i),
    .boot_load_i(boot_load_i),
    .boot_k_i(boot_k_i),
    .boot_h_i(boot_h_i),

    .boot_overlay_en_i(boot_overlay_en_i),
    .boot_copy_start_i(boot_copy_start_i),
    .boot_copy_busy_o(boot_copy_busy_o),
    .boot_copy_done_o(boot_copy_done_o),
    .boot_reset_k_o(boot_reset_k_o),
    .boot_reset_h_o(boot_reset_h_o),
    .boot_ov_hit_o(boot_ov_hit_o),
    .boot_ov_rdata_o(boot_ov_rdata_o),

    .refresh_req_i(refresh_req_i),
    .refresh_ack_o(refresh_ack_o),

    // Hosted-service memory traffic is the bus service/DMA master.
    .service_req_i(xc_mem_req),
    .service_write_i(xc_mem_write),
    .service_addr_i({9'd0, xc_mem_addr}),
    .service_wdata_i(xc_mem_wdata),
    .service_be_i(6'h3F),
    .service_size_i(2'b00),
    .service_ready_o(xc_mem_ready),
    .service_rdata_o(xc_mem_rdata),
    .service_error_o(),

    .sram_req_o(sram_req_o),
    .sram_write_o(sram_write_o),
    .sram_addr_o(sram_addr_o),
    .sram_wdata_o(sram_wdata_o),
    .sram_be_o(sram_be_o),
    .sram_ready_i(sram_ready_i),
    .sram_rdata_i(sram_rdata_i),
    .sram_error_i(sram_error_i),

    .dram_refresh_busy_i(dram_refresh_busy_i),
    .page_index_o(page_index_o),
    .page_fault_o(page_fault_o),
    .write_error_o(write_error_o),

    .xc_req_o(xc_req),
    .xc_opcode_o(xc_opcode),
    .xc_ea_o(xc_ea),
    .xc_m14_o(xc_m14),
    .xc_a_o(xc_a),
    .xc_r_o(xc_r),
    .xc_return_k_o(xc_return_k),
    .xc_return_h_o(xc_return_h),
    .xc_supervisor_o(xc_supervisor),
    .xc_privileged_o(xc_privileged),
    .xc_done_i(xc_done),
    .xc_a_i(xc_a_result),
    .xc_a_we_i(xc_a_we),
    .xc_r_i(xc_r_result),
    .xc_r_we_i(xc_r_we),
    .xc_halt_i(xc_halt),
    .xc_trap_i(xc_trap),
    .xc_unsupported_i(xc_unsupported),
    .xc_vector_i(xc_vector),

    .irq_src_i(irq_src_i),
    .irq_mask_i(irq_mask_i),
    .irq_vector_base_i(irq_vector_base_i),
    .irq_ack_o(irq_ack_o),
    .irq_pending_o(irq_pending_o),
    .irq_index_o(irq_index_o),
    .irq_valid_o(irq_valid_o),
    .irq_vector_o(irq_vector_o),
    .irq_supervisor_o(irq_supervisor_o),
    .irq_return_k_o(irq_return_k_o),
    .irq_return_h_o(irq_return_h_o),

    .sup_profile_hosted_i(profile_hosted_i),
    .sup_service_present_i(service_present_i),
    .sup_profile_hosted_o(sup_profile_hosted_o),
    .sup_privileged_o(sup_privileged_o),
    .sup_saved_privileged_o(sup_saved_privileged_o),
    .sup_xc_vector_valid_o(sup_xc_vector_valid_o),
    .sup_xc_vector_o(sup_xc_vector_o),
    .sup_service_select_o(sup_service_select_o),
    .sup_xc_trap_o(sup_xc_trap_o),
    .sup_service_present_o(sup_service_present_o),
    .sup_fault_count_o(sup_fault_count_o),
    .sup_fault_overflow_o(sup_fault_overflow_o),
    .sup_fault_last_code_o(sup_fault_last_code_o),

    .mmu_bypass_i(mmu_bypass_i),
    .mmu_csr_we_i(mmu_csr_we_i),
    .mmu_csr_addr_i(mmu_csr_addr_i),
    .mmu_csr_wdata_i(mmu_csr_wdata_i),
    .mmu_rom_en_i(mmu_rom_en_i),
    .mmu_rom_base_i(mmu_rom_base_i),
    .mmu_rom_end_i(mmu_rom_end_i),
    .mmu_paddr_o(mmu_paddr_o),
    .mmu_sys_addr_o(mmu_sys_addr_o),
    .mmu_fault_o(mmu_fault_o),
    .mmu_fault_code_o(mmu_fault_code_o),
    .mmu_active_o(mmu_active_o),

    .dbg_arm_valid_i(wr_dbg_arm_valid),
    .dbg_arm_xfer_i(wr_dbg_arm_xfer),
    .dbg_arm_mode_i(wr_dbg_arm_mode),
    .dbg_arm_watch_i(wr_dbg_arm_watch),
    .dbg_arm_cont_i(wr_dbg_arm_cont),
    .dbg_prev_abort_o(dbg_prev_abort_o),
    .dbg_fetch_armed_o(dbg_fetch_armed_o),
    .dbg_mem_armed_o(dbg_mem_armed_o),
    .dbg_mode_o(dbg_mode_o),
    .dbg_watch_addr_o(dbg_watch_addr_o),
    .dbg_hit_o(dbg_hit_o),
    .dbg_hit_cont_o(dbg_hit_cont_o),

    .commit_o(commit_o),
    .halt_o(halt_o),
    .trap_o(trap_o),
    .unsupported_o(unsupported_o),
    .valid_o(valid_o),
    .hold_o(hold_o),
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

  // ---------------------------------------------------------------------
  // External extracode machine (math/print/media + dispatch seam).
  // ---------------------------------------------------------------------
  besm6_xc_wrapper u_xc (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),

    // Hosted-service policy CSR.  The enables are tied high so the exposed
    // inputs are authoritative every cycle.
    .profile_hosted_i(profile_hosted_i),
    .profile_we_i(1'b1),
    .profile_hosted_o(),
    .service_present_i(service_present_i),
    .service_present_we_i(1'b1),
    .service_present_o(),

    // IMPORTANT ABI NOTE.  besm6_core drives xc_supervisor_o high for *every*
    // extracode transfer because every transfer runs in supervisor context
    // (besm6_extracode.sv: sup_q <= 1 on any accepted extracode).  The
    // dispatcher's xc_supervisor_i is the narrower "ij/mod/ext/*33/*46/*47
    // boundary" class and routes to a guest vector whenever it is high.  Those
    // six opcodes are already consumed by the CPU and never reach the wrapper,
    // so tying this input low is the correct integration and matches
    // besm6_machine.  Feeding the CPU's context flag here turns a hosted *64
    // into a guest vector and no character is ever printed.
    .xc_supervisor_i(1'b0),
    .xc_privileged_i(xc_privileged),
    .supervisor_ret_i(1'b0),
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

    // E67 debug word; the CPU-side debug-watch owner latches it.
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

    .media_mem_rd_req_o(media_mem_rd_req_o),
    .media_mem_rd_addr_o(media_mem_rd_addr_o),
    .media_mem_rd_ready_i(media_mem_rd_ready_i),
    .media_mem_rd_rdata_i(media_mem_rd_rdata_i),
    .media_mem_rd_error_i(media_mem_rd_error_i),
    .media_mem_wr_req_o(media_mem_wr_req_o),
    .media_mem_wr_addr_o(media_mem_wr_addr_o),
    .media_mem_wr_wdata_o(media_mem_wr_wdata_o),
    .media_mem_wr_ready_i(media_mem_wr_ready_i),
    .media_mem_wr_error_i(media_mem_wr_error_i)
  );

  // E67 debug-watch fields feed the CPU-side owner through the SoC top.  The
  // wrapper decodes the word; the CPU applies the PreviousDebugAbort/cont
  // fallback and arms the watchpoint.  This is the same path used by
  // besm6_machine.
  assign dbg_arm_valid_o = wr_dbg_arm_valid;
  assign dbg_arm_xfer_o  = wr_dbg_arm_xfer;
  assign dbg_arm_mode_o  = wr_dbg_arm_mode;
  assign dbg_arm_watch_o = wr_dbg_arm_watch;
  assign dbg_arm_cont_o  = wr_dbg_arm_cont;

  // CPU extracode request observability.
  assign xc_req_o        = xc_req;
  assign xc_opcode_o     = xc_opcode;
  assign xc_ea_o         = xc_ea;
  assign xc_m14_o        = xc_m14;
  assign xc_a_o          = xc_a;
  assign xc_r_o          = xc_r;
  assign xc_return_k_o   = xc_return_k;
  assign xc_return_h_o   = xc_return_h;
  assign xc_supervisor_o = xc_supervisor;
  assign xc_privileged_o = xc_privileged;
  assign xc_vector_valid_o = xc_vector;

endmodule

`endif  // BESM6_SOC_FULL_TOP_SV
