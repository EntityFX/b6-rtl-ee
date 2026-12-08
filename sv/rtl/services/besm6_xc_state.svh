  // -------------------------------------------------------------------------
  // Wrapper state.
  // -------------------------------------------------------------------------
  logic [2:0]  state_q;
  logic [2:0]  sel_q;
  logic [6:0]  op_q;
  logic [14:0] ea_q;
  // EA masked to 15 bits.  Shared by the *63/*65 table lookups, the *67/*75
  // memory request and the E61/E72/E76 range checks.
  wire  [14:0] sys_ea = ea_q & 15'h7FFF;
  logic [14:0] m14_q;
  logic [47:0] a_q;
  logic [5:0]  r_q;

  // *77 latched 24-bit MMIO word address.
  logic [23:0] mmio_addr_q;

  // Latched terminal result presented in W_DONE.
  logic [47:0] d_a_q;
  logic        d_a_we_q;
  logic [5:0]  d_r_q;
  logic        d_r_we_q;
  logic        d_halt_q;
  logic        d_trap_q;
  logic        d_unsup_q;

  // Latched *67 E67 watch word.  xfer is the raw word field; the CPU-side
  // debug-watch owner applies the PreviousDebugAbort/cont fallback.
  logic        d_arm_valid_q;
  logic [14:0] d_arm_xfer_q;
  logic        d_arm_print_q;
  logic [1:0]  d_arm_mode_q;
  logic [14:0] d_arm_watch_q;
  logic [14:0] d_arm_cont_q;

  // Supervisor route decision for the request currently on the CPU bus.  The
  // _raw names are the supervisor decision; the effective names below are the
  // same signals after the E50..E56 sub-op hardware policy (see
  // besm6_xc_math_policy.svh).  The FSM consumes the effective names.
  logic        disp_vector_valid_raw;
  logic [8:0]  disp_vector_raw;
  logic        disp_service_raw;
  logic        disp_trap;
  logic [2:0]  disp_fault_count;
  logic        disp_fault_overflow;
  logic [3:0]  disp_fault_code;

  logic        disp_vector_valid;
  logic [8:0]  disp_vector;
  logic        disp_service;

  // Latched route result presented with done_o.  A guest-vector route never
  // enters a service; a trap route never looks like a successful service.
  logic        d_vec_valid_q;
  logic [8:0]  d_vec_addr_q;
  logic        d_service_q;

  assign xc_vector_valid_o = d_vec_valid_q;
  assign xc_vector_o       = d_vec_addr_q;
  assign xc_service_o      = d_service_q;

