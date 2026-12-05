// besm6_supervisor -- self-contained privileged/profile policy block.
//
// This module owns only supervisor policy state:
//
//   * the current privileged bit and the privilege saved at supervisor entry;
//   * the native/hosted profile register;
//   * the 80-bit service-present bitmap (one bit per canonical opcode index);
//   * a small fault/trap log with an independent write port and indexed read
//     port.
//
// It deliberately owns no CPU state.  There is no K/H/A/R/C/M register, no
// fetch/decode and no CPU instance here.  The CPU keeps all architectural
// state; this block only answers "guest vector or external service?" and
// records supervisor faults.
//
// Transfer policy for an asserted xc_req_i:
//
//   opcode 64 / 65 (*20 / *21)  -> guest vector 0x170 / 0x171 always;
//   xc_supervisor_i (ij, mod, ext, *33, *46, *47 and other supervisor-boundary
//   forms)                     -> guest vector 0x140 + opcode, in both profiles.
//                                A supervisor boundary is never replaced by a
//                                hosted service;
//   native profile              -> guest vector 0x140 + opcode;
//   hosted profile, bit set     -> service_select_o (external service request);
//   hosted profile, bit clear   -> xc_trap_o and fault-log entry 2 (service
//                                absent), never a silent success;
//   opcode > 79                 -> xc_trap_o and fault-log entry 3 (unknown
//                                opcode), never a vector or service.
//
// Entering any of these supervisor transfers saves xc_privileged_i and sets
// privileged_o.  A supervisor_ret_i pulse restores the saved privilege bit.
// The service-present bitmap and the profile register are CSR state; clear_i
// clears privilege and the fault log but leaves that configuration intact.
//
// profile_hosted_rst_i / service_present_rst_i select the power-on CSR values.
// They default to native/empty (the original reset state); the extracode
// wrapper drives hosted/all-present to preserve its legacy service behavior.
//
// Fault-log entry (48 bits):
//   [47:44] 4'b0000, [43:40] code, [39:25] address, [24:18] opcode,
//   [17:9] vector, [8] saved privilege, [7:0] sequence.
`ifndef BESM6_SUPERVISOR_SV
`define BESM6_SUPERVISOR_SV

module besm6_supervisor (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,

  // Power-on/reset values for the profile and bitmap CSRs.  They default to
  // the original supervisor power-on state (native profile, no services) so
  // existing users are unchanged; the extracode wrapper drives hosted/all-
  // present here to keep its legacy external-service behavior.
  input  logic        profile_hosted_rst_i = 1'b0,
  input  logic [79:0] service_present_rst_i = 80'd0,

  // Native (0) / hosted (1) profile register.
  input  logic        profile_hosted_i,
  input  logic        profile_we_i,
  output logic        profile_hosted_o,

  // Privileged state.  Supervisor entry saves xc_privileged_i and sets
  // privileged_o; supervisor_ret_i restores the saved bit.
  input  logic        supervisor_ret_i,
  output logic        privileged_o,
  output logic        saved_privileged_o,

  // Extracode transfer request and classification from the CPU.
  input  logic        xc_req_i,
  input  logic [6:0]  xc_opcode_i,
  input  logic        xc_supervisor_i,
  input  logic        xc_privileged_i,

  // Transfer decision.  These are valid while xc_req_i is asserted; at most
  // one of xc_vector_valid_o, service_select_o and xc_trap_o is high.
  output logic        xc_vector_valid_o,
  output logic [8:0]  xc_vector_o,
  output logic        service_select_o,
  output logic        xc_trap_o,

  // 80-bit service-present bitmap: bit N corresponds to canonical opcode N.
  input  logic [79:0] service_present_i,
  input  logic        service_present_we_i,
  output logic [79:0] service_present_o,

  // Hardware-backed device map: bit N set means canonical opcode N is a real
  // external device (for the BESM-6: *57 tape/files, *64 print, *70 disk/drum,
  // *71 terminal).  Such a request is answered by the external service in both
  // profiles; it is never sent to the guest 0x140+N vector.  Defaults to zero,
  // so the native profile keeps its pure guest-vector policy unless a machine
  // explicitly declares the hardware.  A supervisor-boundary request still
  // wins: *20/*21 and the ij/mod/ext/*33/*46/*47 class stay guest vectors.
  input  logic [79:0] hardware_service_mask_i = 80'd0,

  // Fault/trap log write port.
  input  logic        fault_we_i,
  input  logic [3:0]  fault_code_i,
  input  logic [6:0]  fault_opcode_i,
  input  logic [8:0]  fault_vector_i,
  input  logic [14:0] fault_addr_i,
  input  logic        fault_privileged_i,
  // Fault/trap log read port (4 entries, 2-bit index).
  input  logic [1:0]  fault_index_i,
  output logic [47:0] fault_log_o,
  output logic        fault_log_valid_o,
  output logic [2:0]  fault_count_o,
  output logic        fault_overflow_o,
  output logic [3:0]  fault_last_code_o
);

  import besm6_pkg::*;

  localparam logic [8:0] SUP_VEC_BASE = EX_VECTOR_BASE;  // 0x140
  localparam logic [8:0] SUP_VEC_20   = EX_VECTOR_20;    // 0x170
  localparam logic [8:0] SUP_VEC_21   = EX_VECTOR_21;    // 0x171

  localparam logic [3:0] FAULT_SERVICE_ABSENT = 4'h2;
  localparam logic [3:0] FAULT_UNKNOWN_OPCODE = 4'h3;

  // Policy/profile state.
  logic        profile_hosted_q;
  logic        priv_q;
  logic        saved_priv_q;
  logic [79:0] service_present_q;

  // Request edge detector (one log entry and one privilege save per request).
  logic        xc_req_q;

  // Fault log state.
  logic [47:0] fault_log_q [0:3];
  logic [1:0]  fault_wr_q;
  logic [2:0]  fault_count_q;
  logic        fault_overflow_q;
  logic [7:0]  fault_seq_q;
  logic [3:0]  fault_last_code_q;

  // Combinational transfer decision.
  logic        is_vec20;
  logic        is_supervisor_boundary;
  logic        opcode_valid;
  logic        service_present;
  logic        hardware_service_present;
  logic        vector_sel;
  logic        service_sel;
  logic        trap_sel;
  logic [8:0]  vector_sel_addr;

  // Fault write selection: software write port wins over an internal trap.
  logic        log_we;
  logic [3:0]  log_code;
  logic [6:0]  log_opcode;
  logic [8:0]  log_vector;
  logic [14:0] log_addr;
  logic        log_privileged;

  logic        xc_accept;
  integer      log_i;

  // ---------------------------------------------------------------------------
  // Guest vector selection.  *20/*21 are fixed vector boundaries; every other
  // guest transfer uses the TO-8 0x140 + canonical-opcode base.
  // ---------------------------------------------------------------------------
  function automatic logic [8:0] vector_for(input logic [6:0] op);
    if (op == OP_S20)
      vector_for = SUP_VEC_20;
    else if (op == OP_S21)
      vector_for = SUP_VEC_21;
    else
      vector_for = SUP_VEC_BASE + {2'b00, op};
  endfunction

  assign xc_accept = xc_req_i && !xc_req_q;

  always_comb begin
    is_vec20 = (xc_opcode_i == OP_S20) || (xc_opcode_i == OP_S21);
    // *20/*21 are vector boundaries even when the CPU does not mark them as
    // the ij/mod/ext/*33/*46/*47 supervisor class.
    is_supervisor_boundary = xc_supervisor_i || is_vec20;
    opcode_valid = (xc_opcode_i <= OP_VLM);

    // Guard the variable bitmap select so an out-of-range opcode cannot
    // produce an X read from the 80-bit register.
    service_present = 1'b0;
    hardware_service_present = 1'b0;
    if (opcode_valid) begin
      service_present = service_present_q[xc_opcode_i];
      hardware_service_present = hardware_service_mask_i[xc_opcode_i];
    end

    vector_sel      = 1'b0;
    service_sel     = 1'b0;
    trap_sel        = 1'b0;
    vector_sel_addr = 9'd0;

    if (!opcode_valid) begin
      trap_sel = 1'b1;
    end else if (is_supervisor_boundary) begin
      vector_sel      = 1'b1;
      vector_sel_addr = vector_for(xc_opcode_i);
    end else if (hardware_service_present) begin
      // A real device is not a guest handler: disk/drum/print/terminal
      // extracodes go to the external service in either profile.  This is the
      // E70 hook that keeps a native boot from trapping to 0x140+70 (0o570).
      service_sel = 1'b1;
    end else if (!profile_hosted_q) begin
      // Native profile: the guest owns the handler.
      vector_sel      = 1'b1;
      vector_sel_addr = vector_for(xc_opcode_i);
    end else if (service_present) begin
      // Hosted profile: only an explicitly present external service is
      // selected.  There is no implicit substitution of a guest handler.
      service_sel = 1'b1;
    end else begin
      trap_sel = 1'b1;
    end

    xc_vector_valid_o = xc_req_i && vector_sel;
    xc_vector_o       = (xc_req_i && vector_sel) ? vector_sel_addr : 9'd0;
    service_select_o  = xc_req_i && service_sel;
    xc_trap_o         = xc_req_i && trap_sel;
  end

  // ---------------------------------------------------------------------------
  // Fault-log write-port selection.
  // ---------------------------------------------------------------------------
  always_comb begin
    log_we         = fault_we_i;
    log_code       = fault_code_i;
    log_opcode     = fault_opcode_i;
    log_vector     = fault_vector_i;
    log_addr       = fault_addr_i;
    log_privileged = fault_privileged_i;

    if (xc_accept && trap_sel && !fault_we_i) begin
      log_we         = 1'b1;
      log_code       = opcode_valid ? FAULT_SERVICE_ABSENT
                                    : FAULT_UNKNOWN_OPCODE;
      log_opcode     = xc_opcode_i;
      log_vector     = 9'd0;
      log_addr       = 15'd0;
      log_privileged = xc_privileged_i;
    end
  end

  // ---------------------------------------------------------------------------
  // Fault-log read port.
  // ---------------------------------------------------------------------------
  always_comb begin
    fault_log_o       = 48'd0;
    fault_log_valid_o = 1'b0;
    if ({1'b0, fault_index_i} < fault_count_q) begin
      fault_log_o       = fault_log_q[fault_index_i];
      fault_log_valid_o = 1'b1;
    end
  end

  assign profile_hosted_o    = profile_hosted_q;
  assign privileged_o        = priv_q;
  assign saved_privileged_o  = saved_priv_q;
  assign service_present_o   = service_present_q;
  assign fault_count_o       = fault_count_q;
  assign fault_overflow_o    = fault_overflow_q;
  assign fault_last_code_o   = fault_last_code_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      profile_hosted_q  <= profile_hosted_rst_i;
      priv_q            <= 1'b0;
      saved_priv_q      <= 1'b0;
      service_present_q <= service_present_rst_i;
      xc_req_q          <= 1'b0;
      fault_wr_q        <= 2'd0;
      fault_count_q     <= 3'd0;
      fault_overflow_q  <= 1'b0;
      fault_seq_q       <= 8'd0;
      fault_last_code_q <= 4'd0;
      for (log_i = 0; log_i < 4; log_i = log_i + 1)
        fault_log_q[log_i] <= 48'd0;
    end else if (clear_i) begin
      // CPU/machine clear: privilege and logged faults are dropped.  The
      // profile register and service-present bitmap remain CSR configuration.
      priv_q            <= 1'b0;
      saved_priv_q      <= 1'b0;
      xc_req_q          <= 1'b0;
      fault_wr_q        <= 2'd0;
      fault_count_q     <= 3'd0;
      fault_overflow_q  <= 1'b0;
      fault_seq_q       <= 8'd0;
      fault_last_code_q <= 4'd0;
      for (log_i = 0; log_i < 4; log_i = log_i + 1)
        fault_log_q[log_i] <= 48'd0;
    end else begin
      xc_req_q <= xc_req_i;

      if (profile_we_i)
        profile_hosted_q <= profile_hosted_i;
      if (service_present_we_i)
        service_present_q <= service_present_i;

      if (xc_accept) begin
        // Supervisor entry saves the incoming privilege and makes the block
        // privileged.  The entry wins over a same-cycle return.
        saved_priv_q <= xc_privileged_i;
        priv_q       <= 1'b1;
      end else if (supervisor_ret_i) begin
        priv_q <= saved_priv_q;
      end

      if (log_we) begin
        fault_log_q[fault_wr_q] <= {4'b0000, log_code, log_addr, log_opcode,
                                    log_vector, log_privileged, fault_seq_q};
        fault_last_code_q <= log_code;
        fault_seq_q       <= fault_seq_q + 8'd1;
        fault_wr_q        <= fault_wr_q + 2'd1;
        if (fault_count_q != 3'd4)
          fault_count_q <= fault_count_q + 3'd1;
        else
          fault_overflow_q <= 1'b1;
      end
    end
  end

endmodule

`endif  // BESM6_SUPERVISOR_SV
