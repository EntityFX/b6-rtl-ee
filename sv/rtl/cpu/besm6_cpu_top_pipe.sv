// besm6_cpu_top_pipe -- SoC-facing boundary for the pipeline core (M3.1
// EX1/EX2 split).
//
// The external port list is identical to `besm6_cpu_top`, so the same board
// harness, memory controller and bus adapters can drive either CPU boundary.
// This file is *not* in sv/rtl/besm6_rtl.f and is not selected by the machine
// or SoC; M4b1 only proves it against the golden CPU through the real
// `besm6_mem_controller` and `besm6_ram`.
//
// Mapping summary:
//
//   fetch : pipeline fetch valid/ready/data/fault -> the same external port.
//           `fetch_req_o` is qualified by !rst && !boot_load_i so the stale
//           reset PC can never enter the fetch FIFO during bootstrap.
//   data  : pipeline valid/ready word port -> the same external port; byte
//           enables are permanently full-word and size is ignored.
//   xc_*  : pipeline ext_* request/done boundary.  Return-K/H and privileged
//           status are not published by the M4a pipeline core, so they are
//           tied off here and documented for M4b2.
//   fault : fetch_error_i tags the fetched half-word; mem_error_i becomes a
//           precise data-side fault on the owning instruction.
//   rest  : IRQ, debug-watch and supervisor observability are direct; commit/
//           halt/trap/unsupported come from the pipeline commit status.
//
// The wrapper performs no architectural work and contains no service logic.
`ifndef BESM6_CPU_TOP_PIPE_SV
`define BESM6_CPU_TOP_PIPE_SV

// Self-contained compile support, matching besm6_core_pipe.sv.  Every included
// file has an include guard, so a filelist that also names the pipeline files
// is harmless.
`include "cpu/besm6_core_pipe.sv"

module besm6_cpu_top_pipe (
  input  logic                     clk,
  input  logic                     rst,

  // Architectural/environment control.
  input  logic                     clear_i,
  input  logic                     privileged_i,
  input  logic                     boot_load_i,
  input  logic [14:0]              boot_k_i,
  input  logic                     boot_h_i,

  // Fetch port.
  output logic [14:0]              fetch_addr_o,
  output logic [16:0]              fetch_paddr_o,
  output logic                     fetch_req_o,
  input  logic                     fetch_ready_i,
  input  logic [47:0]              fetch_data_i,
  input  logic                     fetch_error_i,

  // Data memory port (whole 48-bit words only).
  output logic                     mem_req_o,
  output logic                     mem_write_o,
  output logic [14:0]              mem_addr_o,
  output logic [16:0]              mem_paddr_o,
  output logic [47:0]              mem_wdata_o,
  output logic [5:0]               mem_be_o,
  output logic [1:0]               mem_size_o,
  input  logic                     mem_ready_i,
  input  logic [47:0]              mem_rdata_i,
  input  logic                     mem_error_i,

  // Extracode / supervisor boundary.
  output logic                     xc_req_o,
  output logic [6:0]               xc_opcode_o,
  output logic [14:0]              xc_ea_o,
  output logic [14:0]              xc_m14_o,
  output logic [47:0]              xc_a_o,
  output logic [5:0]               xc_r_o,
  output logic [14:0]              xc_return_k_o,
  output logic                     xc_return_h_o,
  output logic                     xc_supervisor_o,
  output logic                     xc_privileged_o,
  input  logic                     xc_done_i,
  input  logic [47:0]              xc_a_i,
  input  logic                     xc_a_we_i,
  input  logic [5:0]               xc_r_i,
  input  logic                     xc_r_we_i,
  input  logic                     xc_halt_i,
  input  logic                     xc_trap_i,
  input  logic                     xc_unsupported_i,
  input  logic                     xc_vector_i,
  // Native privileged completion for 032/033.  High selects the ext req/done
  // service for those two decoded commands instead of the guest vector.
  input  logic                     xc_native_i = 1'b0,
  // E75(16) arithmetic-intercept request, same default as besm6_cpu_top.
  input  logic                     xc_intercept_set_i = 1'b0,

  // Native privileged-op observation.  With xc_native_i low, OP_MOD/OP_EXT/
  // OP_S33 keep the historical guest-vector classification, so xc_req_o never
  // pulses for them and these pass-throughs let a SoC tap the registered
  // opcode/EA/A while the vector is pending.  With xc_native_i high the
  // extracode boundary requests the xc req/done service for 032/033 instead;
  // the SoC then supplies xc_done_i/xc_a_i/xc_a_we_i and the core commits A
  // on reads and continues at the sequential next half.
  output logic                     ext_vector_valid_o,
  output logic [8:0]               ext_vector_addr_o,

  // 002 «рег» retire-time write mirror for the SoC native-I/O tap.
  output logic                     reg002_we_o,
  output logic [7:0]               reg002_addr_o,
  output logic [47:0]              reg002_data_o,
  output logic                     ext_vector_commit_o,
  output logic [14:0]              ext_vector_commit_k_o,
  output logic                     ext_vector_commit_h_o,

  // Interrupt boundary.
  input  logic                     irq_i,
  input  logic [8:0]               irq_vector_i,
  output logic                     irq_ack_o,
  output logic [14:0]              irq_return_k_o,
  output logic                     irq_return_h_o,
  output logic                     irq_supervisor_o,

  // Native supervisor return ABI observability.
  output logic [1:0]               sup_mode_o,
  output logic [14:0]              sup_saved_flags_o,
  output logic [14:0]              sup_m26_o,
  output logic [14:0]              sup_m27_o,
  output logic [14:0]              sup_status_o,
  output logic                     sup_ret_o,

  // Real RP/RZ MMU privileged-state bootstrap/debug and observability.  The
  // running OS changes PSW/RUU through the architectural instructions and the
  // trap/return path; these ports are for the SoC supervisor block and for
  // debug/test seeding.  Defaults leave the architectural reset image.
  input  logic                     psw_load_we_i = 1'b0,
  input  logic [14:0]              psw_load_i = 15'd0,
  input  logic                     ruu_load_we_i = 1'b0,
  input  logic [8:0]               ruu_load_i = 9'o4,
  input  logic [47:0]              grp_wired_i = 48'd0,
  // Real-machine ABI: 32-entry supervisor M[]/PSW writes.  The SoC boundary
  // defaults to enabled; the legacy core-to-core lockstep harness ties it 0.
  input  logic                     kernel_abi_i = 1'b1,
  output logic [14:0]              mmu_psw_o,
  output logic [8:0]               mmu_ruu_o,
  output logic                     mmu_supervisor_o,
  output logic [47:0]              mmu_grp_o,
  output logic [5:0]               mmu_ruu_ctrl_o,
  output logic [14:0]              mmu_eret_o,
  output logic                     mmu_eret_valid_o,
  output logic [14:0]              mmu_spsw_o,
  output logic                     mmu_fault_o,
  output logic [1:0]               mmu_fault_kind_o,
  output logic [4:0]               mmu_fault_page_o,

  // Debug-watch arm/observe (C# ProcessorDebugWatch / E67).
  input  logic                     dbg_arm_valid_i,
  input  logic [14:0]              dbg_arm_xfer_i,
  input  logic [1:0]               dbg_arm_mode_i,
  input  logic [14:0]              dbg_arm_watch_i,
  input  logic [14:0]              dbg_arm_cont_i,
  output logic [14:0]              dbg_prev_abort_o,
  output logic                     dbg_fetch_armed_o,
  output logic                     dbg_mem_armed_o,
  output logic [1:0]               dbg_mode_o,
  output logic [14:0]              dbg_watch_addr_o,
  output logic                     dbg_hit_o,
  output logic [14:0]              dbg_hit_cont_o,

  // Commit / terminal / architectural observability.
  output logic                     commit_o,
  output logic                     halt_o,
  output logic                     trap_o,
  output logic                     unsupported_o,
  output logic                     valid_o,
  output logic                     hold_o,
  output logic [63:0]              retired_o,
  output logic [6:0]               opcode_o,
  output logic [1:0]               stage_o,
  output logic [47:0]              a_o,
  output logic [47:0]              y_o,
  output logic [5:0]               r_o,
  output logic [14:0]              k_o,
  output logic                     h_o,
  output logic [14:0]              c_o,
  output logic                     c_active_o,
  output logic [14:0]              ea_o,
  output logic [14:0]              effective_addr_o,
  output logic [224:0]             m_flat_o
);
  import besm6_pkg::*;

  // Pipeline fetch request, qualified exactly like the golden boundary so the
  // bootstrap K/H load cannot be followed by a fetch of the reset PC.
  logic        pipe_fetch_req;
  logic        if_id_valid;
  logic        id_ex_valid;
  logic        ex2_valid;
  logic        ex_wb_valid;
  logic [23:0] ex_wb_w;
  logic        if_stalled;

  assign fetch_req_o    = pipe_fetch_req & ~rst & ~boot_load_i;

  // Whole-word data transfers only, matching the frozen golden boundary.
  assign mem_be_o       = 6'h3F;
  assign mem_size_o     = 2'd0;

  // The pipeline has separate fetch and data fault inputs.  A fetch error is
  // tagged with the fetched half-word; a data error is attached to the owning
  // instruction at MEM-WB and becomes a precise fault.
  // The pipeline exposes optional trace/queue observability that this SoC
  // boundary does not publish.  Those outputs are intentionally left open.
  /* verilator lint_off PINCONNECTEMPTY */
  besm6_core_pipe u_pipe (
    .clk(clk),
    .rst(rst),
    .boot_load_i(boot_load_i),
    .boot_k_i(boot_k_i),
    .boot_h_i(boot_h_i),

    .clear_i(clear_i),
    .completion_held_i(1'b0),
    .fault_i(1'b0),
    .psw_load_we_i(psw_load_we_i),
    .psw_load_i(psw_load_i),
    .ruu_load_we_i(ruu_load_we_i),
    .ruu_load_i(ruu_load_i),
    .grp_wired_i(grp_wired_i),
    .kernel_abi_i(kernel_abi_i),
    .xc_intercept_set_i(xc_intercept_set_i),
    .intercept_pending_o(),
    .intercept_taken_o(),

    .flush_all_i(1'b0),
    .redirect_i(1'b0),
    .redirect_k_i(15'd0),
    .redirect_h_i(1'b0),
    .ext_skip_half_i(1'b0),

    .ext_req_o(xc_req_o),
    .ext_opcode_o(xc_opcode_o),
    .ext_ea_o(xc_ea_o),
    .ext_m14_o(xc_m14_o),
    .ext_a_o(xc_a_o),
    .ext_r_o(xc_r_o),
    .ext_done_i(xc_done_i),
    .ext_a_i(xc_a_i),
    .ext_a_we_i(xc_a_we_i),
    .ext_r_i(xc_r_i),
    .ext_r_we_i(xc_r_we_i),
    .ext_halt_i(xc_halt_i),
    .ext_trap_i(xc_trap_i | xc_unsupported_i),
    .ext_vector_i(xc_vector_i),
    .ext_native_i(xc_native_i),
    .ext_busy_o(),
    .ext_done_o(),
    .ext_vector_valid_o(ext_vector_valid_o),
    .ext_vector_addr_o(ext_vector_addr_o),
    .ext_supervisor_o(xc_supervisor_o),

    .fetch_req_o(pipe_fetch_req),
    .fetch_addr_o(fetch_addr_o),
    .fetch_paddr_o(fetch_paddr_o),
    .fetch_ready_i(fetch_ready_i & ~rst & ~boot_load_i),
    .fetch_data_i(fetch_data_i),
    .fetch_fault_i(fetch_error_i),

    .data_req_o(mem_req_o),
    .data_write_o(mem_write_o),
    .data_addr_o(mem_addr_o),
    .data_paddr_o(mem_paddr_o),
    .data_wdata_o(mem_wdata_o),
    .data_ready_i(mem_ready_i),
    .data_rdata_i(mem_rdata_i),
    .store_word_o(),
    .store_buffer_flat_o(),
    .store_forward_hit_o(),
    .data_fault_i(mem_error_i),

    .invalidate_valid_i(1'b0),
    .invalidate_addr_i(15'd0),

    .if_pc_k_o(),
    .if_pc_h_o(),
    .if_stalled_o(if_stalled),
    .fifo_empty_o(),
    .fifo_full_o(),
    .fifo_count_o(),

    .if_id_valid_o(if_id_valid),
    .if_id_w_o(),
    .if_id_k_o(),
    .if_id_h_o(),
    .if_id_word_addr_o(),
    .if_id_word_valid_o(),
    .if_id_fetch_fault_o(),
    .if_id_pred_next_k_o(),
    .if_id_pred_next_h_o(),

    .id_ex_valid_o(id_ex_valid),
    .id_ex_w_o(),
    .id_ex_k_o(),
    .id_ex_h_o(),
    .id_ex_fetch_fault_o(),

    .ex_wb_valid_o(ex_wb_valid),
    .ex_wb_w_o(ex_wb_w),
    .ex_wb_k_o(),
    .ex_wb_h_o(),
    .ex_wb_fetch_fault_o(),
    .ex2_valid_o(ex2_valid),

    .hazard_stall_id_o(),
    .hazard_stall_if_o(),
    .hazard_flush_if_id_o(),
    .hazard_flush_id_ex_o(),
    .hazard_flush_ex_wb_o(),
    .fwd_a_o(),
    .fwd_y_o(),
    .fwd_r_o(),
    .fwd_c_o(),
    .fwd_m0_o(),
    .fwd_m1_o(),

    .retired_o(retired_o),
    .retire_o(commit_o),
    .a_o(a_o),
    .y_o(y_o),
    .r_o(r_o),
    .k_o(k_o),
    .h_o(h_o),
    .c_o(c_o),
    .c_active_o(c_active_o),
    .m_flat_o(m_flat_o),
    .pipe_unsupported_o(unsupported_o),
    .pipe_trap_o(trap_o),
    .pipe_fatal_o(),
    .pipe_halted_o(halt_o),
    .pipe_fault_o(),

    .sup_mode_o(sup_mode_o),
    .sup_saved_flags_o(sup_saved_flags_o),
    .sup_m26_o(sup_m26_o),
    .sup_m27_o(sup_m27_o),
    .sup_status_o(sup_status_o),
    .sup_ret_o(sup_ret_o),

    .mmu_psw_o(mmu_psw_o),
    .mmu_ruu_o(mmu_ruu_o),
    .mmu_supervisor_o(mmu_supervisor_o),
    .mmu_grp_o(mmu_grp_o),
    .mmu_ruu_ctrl_o(mmu_ruu_ctrl_o),
    .mmu_eret_o(mmu_eret_o),
    .mmu_eret_valid_o(mmu_eret_valid_o),
    .mmu_spsw_o(mmu_spsw_o),
    .mmu_fault_o(mmu_fault_o),
    .mmu_fault_kind_o(mmu_fault_kind_o),
    .mmu_fault_page_o(mmu_fault_page_o),
    .reg002_we_o(reg002_we_o),
    .reg002_addr_o(reg002_addr_o),
    .reg002_data_o(reg002_data_o),
    .ext_vector_commit_o(ext_vector_commit_o),
    .ext_vector_commit_k_o(ext_vector_commit_k_o),
    .ext_vector_commit_h_o(ext_vector_commit_h_o),

    .irq_i(irq_i),
    .irq_vector_i(irq_vector_i),
    .irq_ack_o(irq_ack_o),
    .irq_return_k_o(irq_return_k_o),
    .irq_return_h_o(irq_return_h_o),
    .irq_supervisor_o(irq_supervisor_o),

    .dbg_arm_valid_i(dbg_arm_valid_i),
    .dbg_arm_xfer_i(dbg_arm_xfer_i),
    .dbg_arm_mode_i(dbg_arm_mode_i),
    .dbg_arm_watch_i(dbg_arm_watch_i),
    .dbg_arm_cont_i(dbg_arm_cont_i),
    .dbg_prev_abort_o(dbg_prev_abort_o),
    .dbg_fetch_armed_o(dbg_fetch_armed_o),
    .dbg_mem_armed_o(dbg_mem_armed_o),
    .dbg_mode_o(dbg_mode_o),
    .dbg_watch_addr_o(dbg_watch_addr_o),
    .dbg_hit_o(dbg_hit_o),
    .dbg_hit_cont_o(dbg_hit_cont_o)
  );
  /* verilator lint_on PINCONNECTEMPTY */

  // The M4a pipeline core does not publish a general EA or the extracode
  // return-K/H/privileged image.  These boundary observability pins are kept
  // for port compatibility and will be filled by M4b2 SoC integration.
  assign ea_o               = 15'd0;
  assign effective_addr_o   = 15'd0;
  assign xc_return_k_o      = 15'd0;
  assign xc_return_h_o      = 1'b0;
  assign xc_privileged_o    = 1'b0;

  // Commit-stage observability.  `stage_o` is a 2-bit coarse view:
  // 0=idle, 1=IF/ID or ID/EX, 2=EX1/EX2, 3=EX/MEM-WB (commit).
  // `hold_o` is the pipeline IF stall.
  assign valid_o  = ex_wb_valid;
  assign hold_o   = if_stalled;
  assign opcode_o = opcode_of(ex_wb_w);
  assign stage_o  = ex_wb_valid ? 2'd3 :
                    ex2_valid   ? 2'd2 :
                    id_ex_valid ? 2'd1 :
                    if_id_valid ? 2'd1 : 2'd0;

endmodule

`endif  // BESM6_CPU_TOP_PIPE_SV
