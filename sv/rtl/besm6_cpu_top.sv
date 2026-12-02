// besm6_cpu_top -- frozen synthesizable CPU boundary around `besm6_core`.
//
// This top level is deliberately thin: it instantiates the existing
// `besm6_core` and adapts the older internal handshake (fetch_valid/
// phase_fetch, ext_* ABI, direct memory ready) to the clean board-facing
// interfaces requested for the SoC integration:
//
//   * fetch:     request/ready/error data port driven from K/H;
//   * data:      48-bit word port with fixed full-word byte enables;
//   * extracode: explicit xc_* request/done boundary;
//   * IRQ:       native level input consumed by the CPU at RETIRE;
//   * debug:     E67 arm/observe pass-through;
//   * commit:    retire/halt/trap/retired and architectural observability.
//
// Step 1 scope (explicitly NOT full native support):
//
//   * Native fetch request/ready/error is not implemented inside the core.
//     `fetch_req_o` is the core RPK (idle) request qualified by reset and boot;
//     `phase_fetch_i` is tied high and `fetch_valid_i` is
//     `fetch_ready_i & !fetch_error_i & !boot_load_i & !rst`, which is the
//     existing harness behavior after boot.
//   * `mem_be_o` is permanently 6'h3F (all six 8-bit lanes) and
//     `mem_size_o` is 2'd0: the core only transfers whole 48-bit words.
//   * Native interrupt entry/return is owned by the CPU.  A level on `irq_i`
//     is captured and accepted only at RETIRE; `irq_vector_i` supplies the
//     jump target, `irq_return_k_o`/`irq_return_h_o` publish the saved return
//     position and `irq_ack_o` pulses for one cycle on acceptance.  The
//     external controller (besm6_irq_ctrl or an equivalent) still owns cause
//     masking/latching and is not instantiated here.
//   * `xc_r_o` is the architectural R observable, matching the way
//     `besm6_machine` feeds `.r_i(r_o)` into `besm6_xc_wrapper`.
//   * Fetch/data errors are ORed into the core `fault_i` input, so Step 1
//     turns them into the core's existing fault/trap path rather than a
//     recoverable bus error protocol.
`ifndef BESM6_CPU_TOP_SV
`define BESM6_CPU_TOP_SV

module besm6_cpu_top (
  input  logic                     clk,
  input  logic                     rst,

  // Architectural/environment control.
  input  logic                     clear_i,
  input  logic                     privileged_i,
  input  logic                     boot_load_i,
  input  logic [14:0]              boot_k_i,
  input  logic                     boot_h_i,

  // Fetch port.  Step 1: request is the RPK idle indication; no retry.
  output logic [14:0]              fetch_addr_o,
  output logic                     fetch_req_o,
  input  logic                     fetch_ready_i,
  input  logic [47:0]              fetch_data_i,
  input  logic                     fetch_error_i,

  // Data memory port (whole 48-bit words only in Step 1).
  output logic                     mem_req_o,
  output logic                     mem_write_o,
  output logic [14:0]              mem_addr_o,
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
  // E75(16) arithmetic-intercept request from the external wrapper.  Default 0
  // keeps every existing CPU-boundary instantiation unchanged.
  input  logic                     xc_intercept_set_i = 1'b0,

  // Interrupt boundary.  Native entry is owned by the CPU; cause arbitration
  // and masking stay outside this module.  Added output irq_supervisor_o
  // exposes C# SupervisorMode.Interrupt for an external supervisor block.
  input  logic                     irq_i,
  input  logic [8:0]               irq_vector_i,
  output logic                     irq_ack_o,
  output logic [14:0]              irq_return_k_o,
  output logic                     irq_return_h_o,
  output logic                     irq_supervisor_o,

  // Native supervisor return ABI observability (C# SupervisorControl).
  output logic [1:0]               sup_mode_o,
  output logic [14:0]              sup_saved_flags_o,
  output logic [14:0]              sup_m26_o,
  output logic [14:0]              sup_m27_o,
  output logic [14:0]              sup_status_o,
  output logic                     sup_ret_o,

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
  // Internal fetch qualification for the existing core handshake.
  logic fetch_valid;
  // Core phase indications used only for boundary derivation.
  logic rpk;
  // Core retire is the single-instruction commit indication.
  logic commit;

  // Step 1 fetch adaptation: phase_fetch is always active and a fetch is
  // valid whenever the external fetch port is ready and did not report an
  // error.  It is suppressed during the bootstrap K/H load so the boot cycle
  // cannot also capture a fetch; the core itself gates the request with RPK,
  // so `fetch_req_o` is high only while the CPU is idle and not halted.
  assign fetch_valid      = fetch_ready_i & ~fetch_error_i &
                            ~boot_load_i & ~rst;
  assign fetch_req_o      = rpk & ~rst & ~boot_load_i;
  assign commit_o         = commit;

  // Step 1 data port: whole-word transfers only.
  assign mem_be_o         = 6'h3F;
  assign mem_size_o       = 2'd0;

  // Native IRQ is passed straight through to the core; no service or
  // controller logic is embedded in the CPU boundary.

  besm6_core u_core (
    .clk(clk),
    .rst(rst),
    .boot_load_i(boot_load_i),
    .boot_k_i(boot_k_i),
    .boot_h_i(boot_h_i),
    .clear_i(clear_i),
    .privileged_i(privileged_i),
    // The old core expects an environment phase strobe; in this clean
    // boundary fetch is continuously offered and qualified by ready/valid.
    .phase_fetch_i(1'b1),
    .fetch_valid_i(fetch_valid),
    .fetch_data_i(fetch_data_i),
    // Step 1: bus errors raise the core fault/trap path.
    .fault_i(fetch_error_i | mem_error_i),
    .completion_held_i(1'b0),

    .ext_mem_ready_i(mem_ready_i),
    .ext_mem_rdata_i(mem_rdata_i),
    .mem_req_o(mem_req_o),
    .mem_write_o(mem_write_o),
    .mem_addr_o(mem_addr_o),
    .mem_wdata_o(mem_wdata_o),
    .store_word_o(),
    .store_buffer_flat_o(),

    .ext_req_o(xc_req_o),
    .ext_opcode_o(xc_opcode_o),
    .ext_ea_o(xc_ea_o),
    .ext_m14_o(xc_m14_o),
    .ext_a_o(xc_a_o),
    .ext_done_i(xc_done_i),
    .ext_a_i(xc_a_i),
    .ext_a_we_i(xc_a_we_i),
    .ext_r_i(xc_r_i),
    .ext_r_we_i(xc_r_we_i),
    .ext_halt_i(xc_halt_i),
    // The core boundary has no separate unsupported input; Step 1 promotes an
    // unsupported service response to the existing trap path.
    .ext_trap_i(xc_trap_i | xc_unsupported_i),
    .ext_vector_i(xc_vector_i),
    .xc_intercept_set_i(xc_intercept_set_i),
    .intercept_pending_o(),
    .intercept_taken_o(),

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
    .dbg_hit_cont_o(dbg_hit_cont_o),
    .ext_busy_o(),
    .ext_done_o(),
    .ext_vector_valid_o(),
    .ext_vector_addr_o(),
    .ext_supervisor_o(xc_supervisor_o),
    .ext_privileged_o(xc_privileged_o),
    .ext_return_k_o(xc_return_k_o),
    .ext_return_h_o(xc_return_h_o),

    .irq_i(irq_i),
    .irq_vector_i(irq_vector_i),
    .irq_ack_o(irq_ack_o),
    .irq_return_k_o(irq_return_k_o),
    .irq_return_h_o(irq_return_h_o),
    .irq_supervisor_o(irq_supervisor_o),

    .sup_mode_o(sup_mode_o),
    .sup_saved_flags_o(sup_saved_flags_o),
    .sup_m26_o(sup_m26_o),
    .sup_m27_o(sup_m27_o),
    .sup_status_o(sup_status_o),
    .sup_ret_o(sup_ret_o),
    // No separate ABI R output exists at the core port list.  `xc_r_o` below
    // is the architectural R, matching besm6_machine's wrapper connection.
    .extracode_req_o(),
    .extracode_done_i(1'b0),
    .extracode_result_i(48'd0),

    .fetch_addr_o(fetch_addr_o),
    .opcode_o(opcode_o),
    .stage_o(stage_o),
    .rpk_o(rpk),
    .pvr_o(),
    .spop_o(),
    .izop_o(),
    .retire_o(commit),
    .hold_o(hold_o),
    .valid_o(valid_o),
    .unsupported_o(unsupported_o),
    .trap_o(trap_o),
    .halted_o(halt_o),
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

  // ABI R exposed on the clean boundary.  The core publishes the ABI R value
  // through the architectural R register; this alias mirrors the existing
  // besm6_machine -> besm6_xc_wrapper connection.
  assign xc_r_o = r_o;

endmodule

`endif  // BESM6_CPU_TOP_SV
