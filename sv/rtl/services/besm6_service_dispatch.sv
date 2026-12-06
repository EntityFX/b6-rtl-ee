// besm6_service_dispatch -- CPU extracode request -> policy -> route boundary.
//
// This block is the missing seam between the CPU extracode bus and the
// external service wrapper.  It owns no CPU state and no service logic; it
// exposes the `besm6_supervisor` decision as a small, synthesizable boundary:
//
//     xc_req/opcode/supervisor/privileged
//        -> besm6_supervisor (profile + service-present bitmap)
//        -> guest vector | external service | explicit trap
//
// Route policy (delegated to besm6_supervisor):
//
//   *20 / *21               -> guest vector 0x170 / 0x171, both profiles;
//   xc_supervisor_i         -> guest vector 0x140 + opcode, both profiles;
//   native profile          -> guest vector 0x140 + opcode (never a service);
//   hosted profile, bit set -> external service request;
//   hosted profile, bit 0   -> explicit trap (service absent);
//   opcode > 79             -> explicit trap (unknown opcode).
//
// The profile and service-present bitmap are CSR state.  Their reset values
// are inputs so a machine that previously used the wrapper's implicit hosted
// services can keep that behavior while a native machine can select the guest
// vectors.  At most one decision output is asserted while xc_req_i is high.
//
// This file includes the supervisor by guarded include so the wrapper can stay
// on the existing besm6_rtl.f compile list (the supervisor is not listed there).
`ifndef BESM6_SERVICE_DISPATCH_SV
`define BESM6_SERVICE_DISPATCH_SV

`include "soc/besm6_supervisor.sv"

module besm6_service_dispatch (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,

  // Profile CSR and its reset value.  Hosted = 1 keeps the external services.
  input  logic        profile_hosted_i,
  input  logic        profile_we_i,
  input  logic        profile_hosted_rst_i = 1'b1,
  output logic        profile_hosted_o,

  // 80-bit service-present bitmap CSR and its reset value.  Bit N is canonical
  // opcode N.  A hosted request with a clear bit traps instead of silently
  // succeeding or falling back to a guest handler.
  input  logic [79:0] service_present_i,
  input  logic        service_present_we_i,
  input  logic [79:0] service_present_rst_i = {80{1'b1}},
  output logic [79:0] service_present_o,

  // Hardware-backed device map (bit N = canonical opcode N).  These are real
  // external devices, not guest handlers, so they select the service in both
  // profiles; the native E70 disk/drum hook depends on this.
  input  logic [79:0] hardware_service_mask_i = 80'd0,

  // Privilege save/restore around a supervisor transfer.
  input  logic        supervisor_ret_i = 1'b0,
  output logic        privileged_o,
  output logic        saved_privileged_o,

  // CPU-side extracode request and its supervisor classification.
  input  logic        xc_req_i,
  input  logic [6:0]  xc_opcode_i,
  input  logic        xc_supervisor_i = 1'b0,
  input  logic        xc_privileged_i = 1'b0,

  // Route decision (valid while xc_req_i is asserted).
  output logic        xc_vector_valid_o,
  output logic [8:0]  xc_vector_o,
  output logic        service_select_o,
  output logic        xc_trap_o,

  // Fault-log observability (the log itself lives in the supervisor).
  output logic [2:0]  fault_count_o,
  output logic        fault_overflow_o,
  output logic [3:0]  fault_last_code_o
);

  besm6_supervisor u_supervisor (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .profile_hosted_rst_i(profile_hosted_rst_i),
    .service_present_rst_i(service_present_rst_i),
    .profile_hosted_i(profile_hosted_i),
    .profile_we_i(profile_we_i),
    .profile_hosted_o(profile_hosted_o),
    .supervisor_ret_i(supervisor_ret_i),
    .privileged_o(privileged_o),
    .saved_privileged_o(saved_privileged_o),
    .xc_req_i(xc_req_i),
    .xc_opcode_i(xc_opcode_i),
    .xc_supervisor_i(xc_supervisor_i),
    .xc_privileged_i(xc_privileged_i),
    .xc_vector_valid_o(xc_vector_valid_o),
    .xc_vector_o(xc_vector_o),
    .service_select_o(service_select_o),
    .xc_trap_o(xc_trap_o),
    .service_present_i(service_present_i),
    .service_present_we_i(service_present_we_i),
    .service_present_o(service_present_o),
    .hardware_service_mask_i(hardware_service_mask_i),
    // The dispatcher has no independent fault write port; the supervisor
    // records its own transfer traps.  Read-side state is exported above.
    .fault_we_i(1'b0),
    .fault_code_i(4'd0),
    .fault_opcode_i(7'd0),
    .fault_vector_i(9'd0),
    .fault_addr_i(15'd0),
    .fault_privileged_i(1'b0),
    .fault_index_i(2'd0),
    .fault_log_o(),
    .fault_log_valid_o(),
    .fault_count_o(fault_count_o),
    .fault_overflow_o(fault_overflow_o),
    .fault_last_code_o(fault_last_code_o)
  );

endmodule

`endif  // BESM6_SERVICE_DISPATCH_SV
