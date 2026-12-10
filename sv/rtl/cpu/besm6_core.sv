// Hand-written RTL top level.  Four explicit phases drive a register file,
// address unit, ALU, floating block, decoder and memory handshake.  This is a
// logical CPU description: no guest executor, host arithmetic or device
// service is called.
//
// Data path:
//   fetch half -> W/decoder -> address unit -> memory operand -> ALU/FPU
//   -> RETIRE register file -> K/H branch override
//
// C/M16 is a single register, M0 is constant zero, and the stack pointer is
// M15.  The stack transfer forms (STX/XTS/ITS/STI) use a small two-step IZOP
// memory sequence; floating arithmetic uses the combinational functions in
// besm6_fpu_pkg (CPU arithmetic, not an extracode service).
`ifndef BESM6_CORE_SV
`define BESM6_CORE_SV

// The extracode boundary controller lives in its own file.  The include keeps
// the existing besm6_rtl.f/rtl_sim.py compile list working; the file has its
// own include guard, so a machine wrapper may also list it explicitly.
`include "services/besm6_extracode.sv"

module besm6_core (
  input  logic                     clk,
  input  logic                     rst,

  // Bootstrap K/H load (C# bootstrap starts at 0o2010, left half).
  input  logic                     boot_load_i,
  input  logic [14:0]              boot_k_i,
  input  logic                     boot_h_i,

  // Architectural/environment inputs from the frozen gate CPU boundary.
  input  logic                     clear_i,
  input  logic                     privileged_i,
  input  logic                     phase_fetch_i,
  input  logic                     fetch_valid_i,
  input  logic [47:0]              fetch_data_i,
  input  logic                     fault_i,
  input  logic                     completion_held_i,

  // External memory port.  The internal 8-word store buffer is visible on
  // store_word_o; RAS/CAS/refresh/arbitration are outside this module.
  input  logic                     ext_mem_ready_i,
  input  logic [47:0]              ext_mem_rdata_i,
  output logic                     mem_req_o,
  output logic                     mem_write_o,
  output logic [14:0]              mem_addr_o,
  output logic [47:0]              mem_wdata_o,
  output logic [49:0]              store_word_o,
  output logic [399:0]             store_buffer_flat_o,

  // Clean CPU-side extracode bus.  The CPU only classifies and transfers; a
  // machine wrapper, external service block or guest handler owns all service
  // semantics (math, print, media, system tables).
  output logic                     ext_req_o,
  output logic [6:0]               ext_opcode_o,
  output logic [14:0]              ext_ea_o,
  output logic [14:0]              ext_m14_o,
  output logic [47:0]              ext_a_o,
  input  logic                     ext_done_i = 1'b0,
  input  logic [47:0]              ext_a_i = 48'd0,
  input  logic                     ext_a_we_i = 1'b0,
  input  logic [5:0]               ext_r_i = 6'd0,
  input  logic                     ext_r_we_i = 1'b0,
  input  logic                     ext_halt_i = 1'b0,
  input  logic                     ext_trap_i = 1'b0,
  // E75(16) arithmetic-intercept request from the external wrapper.  This is
  // a one-cycle pulse when the *75 store completes at M14/EA == 16.  The CPU
  // owns the C# InterceptCount state: the request loads exactly one pending
  // intercept (C# assigns InterceptCount = 1, it does not increment).
  input  logic                     xc_intercept_set_i = 1'b0,
  output logic                     intercept_pending_o,
  output logic                     intercept_taken_o,
  // 0: hold completion until the external req/done handshake; 1: transfer to
  // the guest supervisor vector instead of requesting an external service.
  input  logic                     ext_vector_i = 1'b0,
  // *67 E67 debug-watch fields from the external wrapper.  This CPU owns the
  // watchpoint state (C# ProcessorDebugWatch): arming, fetch/memory hits,
  // PreviousDebugAbort and the K=cont abort redirect.
  input  logic                     dbg_arm_valid_i = 1'b0,
  input  logic [14:0]              dbg_arm_xfer_i = 15'd0,
  input  logic [1:0]               dbg_arm_mode_i = 2'd0,
  input  logic [14:0]              dbg_arm_watch_i = 15'd0,
  input  logic [14:0]              dbg_arm_cont_i = 15'd0,
  output logic [14:0]              dbg_prev_abort_o,
  output logic                     dbg_fetch_armed_o,
  output logic                     dbg_mem_armed_o,
  output logic [1:0]               dbg_mode_o,
  output logic [14:0]              dbg_watch_addr_o,
  output logic                     dbg_hit_o,
  output logic [14:0]              dbg_hit_cont_o,
  output logic                     ext_busy_o,
  output logic                     ext_done_o,
  output logic                     ext_vector_valid_o,
  output logic [8:0]               ext_vector_addr_o,
  output logic                     ext_supervisor_o,
  output logic                     ext_privileged_o,
  output logic [14:0]              ext_return_k_o,
  output logic                     ext_return_h_o,

  // Native interrupt boundary.  These ports are additions only: every port of
  // the original core boundary is preserved.  irq_vector_i is the 9-bit vector
  // supplied by an external controller (zero-extended to 15-bit K on entry).
  // irq_supervisor_o reports C# SupervisorMode.Interrupt while the CPU is in
  // the handler, so an external supervisor/profile block can follow the same
  // privilege state as the K/H/ApplyC values owned by besm6_arch_regs.
  input  logic                     irq_i = 1'b0,
  input  logic [8:0]               irq_vector_i = 9'd0,
  output logic                     irq_ack_o,
  output logic [14:0]              irq_return_k_o,
  output logic                     irq_return_h_o,
  output logic                     irq_supervisor_o,

  // Native supervisor return ABI observability (C# SupervisorControl).
  // sup_ret_o is the one-cycle IJ return strobe; the other outputs expose the
  // saved M17/M23/M26/M27/Mode image used to restore the guest context.
  output logic [1:0]               sup_mode_o,
  output logic [14:0]              sup_saved_flags_o,
  output logic [14:0]              sup_m26_o,
  output logic [14:0]              sup_m27_o,
  output logic [14:0]              sup_status_o,
  output logic                     sup_ret_o,

  // Compatibility ports used by the existing smoke harness.  They are
  // aliases of req/done only; extracode_result_i is not published implicitly
  // because that would invent a CPU service result.
  output logic                     extracode_req_o,
  input  logic                     extracode_done_i = 1'b0,
  input  logic [47:0]              extracode_result_i = 48'd0,

  // Observable architectural and phase state.
  output logic [14:0]              fetch_addr_o,
  output logic [6:0]               opcode_o,
  output logic [1:0]               stage_o,  // besm6_pkg::phase_t
  output logic                     rpk_o,
  output logic                     pvr_o,
  output logic                     spop_o,
  output logic                     izop_o,
  output logic                     retire_o,
  output logic                     hold_o,
  output logic                     valid_o,
  output logic                     unsupported_o,
  output logic                     trap_o,
  output logic                     halted_o,
  output logic [63:0]              retired_o,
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
  import besm6_fpu_pkg::*;

  // Read address selectors shared with the decoder encoding.
  localparam logic [1:0] RA_EFF       = 2'd0;
  localparam logic [1:0] RA_M15_MINUS = 2'd1;
  localparam logic [1:0] RA_STI_LOAD  = 2'd2;

  logic [23:0] fetch_half;
  logic [23:0] w_q;
  logic [23:0] half_word;
  logic [14:0] ea_field;
  logic [3:0]  reg_field;
  logic [OPCODE_W-1:0] opcode;

  logic        d_valid;
  logic        d_unsupported;
  logic        d_trap;
  logic        d_halted;
  logic        d_privileged;
  logic        d_extracode;
  logic        d_write_memory;
  logic        d_write_a;
  logic        d_write_y;
  logic        d_write_r;
  logic        d_write_m;
  logic        d_write_c;
  logic        d_m_target_from_eff;
  logic        d_m_target_from_field;
  logic        d_branch;
  logic        d_operand_read;
  logic        d_mem_first_write;
  logic        d_mem_read;
  logic [1:0]  d_read_addr_sel;
  logic        d_first_addr_sel;
  logic        d_m15_dec;
  logic        d_m15_inc;
  logic        d_stack_load;
  logic        d_write_m_extra;
  logic        d_fp_active;
  logic [4:0]  d_fp_op;
  logic [2:0]  d_alu_op;
  logic [2:0]  d_rmode;
  logic [2:0]  d_a_source;
  logic [3:0]  d_m_source;
  logic [2:0]  d_y_source;
  logic [2:0]  d_branch_source;

  logic [14:0] selected_m;
  logic [14:0] branch_addr;
  logic        branch_take;

  logic [47:0] operand_from_mem;
  logic [47:0] operand_q;
  logic [51:0] alu_result;
  logic        alu_carry;
  logic        alu_zero;
  logic        alu_negative;
  logic        alu_unsupported;
  logic [96:0] fpu_res;

  logic [47:0] a_next;
  logic [47:0] y_next;
  logic [5:0]  r_next;
  logic [14:0] c_next;
  logic [14:0] c_value;
  logic [14:0] m_next;
  logic [3:0]  m_write_addr;
  logic [14:0] m_reg_val;
  logic [14:0] m_target_val;
  logic [14:0] m_regs [1:15];
  logic [14:0] m_read [0:15];
  logic [224:0] m_flat;

  logic mem_write;
  logic mem_req;
  logic mem_ready;
  logic spop_ready;
  logic op_done;

  // Multi-step IZOP memory sequence.
  logic [1:0]  mx_q;
  logic        mem_step_gap_q;
  logic [1:0]  mem_steps;
  logic        mem_step_valid;
  logic        mem_step_write;
  logic [14:0] mem_step_addr;
  logic [14:0] mem_w1_addr;
  logic [14:0] mem_r1_addr;
  logic [14:0] sti_load_addr;
  logic        mem_read_ack;

  logic        halted_q;
  logic        atx_stack;
  logic        m_write_en;
  logic        m_write_b_en;
  logic [14:0] m_write_b_next;
  logic [3:0]  m_write_b_addr;
  logic        c_write_en;
  logic        psw_reg0_form;
  logic [14:0] psw_reg0_next;
  logic [14:0] psw_arch;
  logic        trap_any;

  // Native interrupt entry state.  The level is edge-detected into a sticky
  // pending bit; acceptance happens only on a RETIRE strobe.  irq_active_q is
  // the C# SupervisorMode.Interrupt state and is cleared by IJ(reg=3).
  logic        irq_level_q;
  logic        irq_pending_q;
  logic        irq_ack_q;
  logic        irq_active_q;
  logic        irq_return_h_q;
  logic        irq_return_c_active_q;
  logic [14:0] irq_return_k_q;
  logic        irq_block;
  logic        irq_take;
  logic        irq_ret_take;
  logic        privileged_eff;

  // Native supervisor return ABI.  besm6_arch_regs owns the saved image; the
  // core only classifies the transfer and forwards the selector.  The saved
  // M26/M27/status/flag values are exposed for verification and SoC wiring.
  logic [1:0]  sup_mode;
  logic [14:0] sup_saved_flags;
  logic [14:0] sup_m26;
  logic [14:0] sup_m27;
  logic [14:0] sup_status;
  logic        sup_ret_instr;
  logic        sup_ret_take;
  logic        sup_ext_entry;
  logic        d_operand_read_raw;

  // C# arithmetic intercept (Processor.Intercept).  E75(16) sets one pending
  // intercept; an overflow/div-zero on a floating instruction consumes it and
  // redirects K to INTERCEPT_ADDR with H=0, C=0 and ApplyC=0.  C#
  // ProcessorState.InterceptAddress defaults to 16 decimal; the RTL has no
  // supervisor-writable intercept-address register yet (documented gap).
  localparam logic [14:0] INTERCEPT_ADDR = 15'd16;
  logic        intercept_pending_q;
  logic        intercept_div_zero;
  logic        intercept_overflow;
  logic        intercept_cond;
  logic        intercept_take;

  // Stack / address helpers.
  logic [14:0] c_applied_addr;
  logic [14:0] m15_au;
  logic        predec;
  logic        sti_target15;

  // CPU-side extracode boundary state.
  logic        ext_start;
  logic        ext_done_eff;
  logic        ext_busy;
  logic        ext_done;
  logic        ext_req;
  logic        ext_halt;
  logic        ext_trap;
  logic        ext_unsupported;
  logic        ext_a_we;
  logic [47:0] ext_a_result;
  logic        ext_r_we;
  logic [5:0]  ext_r_abi;
  logic [5:0]  ext_r_result;
  logic        ext_m14_we;
  logic        ext_vector_valid;
  logic [8:0]  ext_vector_addr;
  // The external wrapper decides the route only after the CPU has entered
  // EX_REQ, so its guest-vector answer arrives with ext_done_i, not at
  // start_i.  Combine the local (CPU-owned *20/*21 and supervisor) vector
  // with that late external decision at RETIRE.  Hosted service completions
  // never assert ext_vector_i, so their A/R results are unchanged.
  logic        ext_vector_late;
  logic        ext_vector_pending_q;
  logic [8:0]  ext_vector_pending_addr_q;
  logic        ext_vector_valid_eff;
  logic [8:0]  ext_vector_addr_eff;
  logic        ext_branch;
  logic        ext_skip_half;
  logic        ext_logical_r;
  logic        branch_take_final;
  logic [14:0] branch_addr_final;
  logic        trap_latched_q;
  logic        unsupported_latched_q;

  // Debug-watch owner (C# ProcessorDebugWatch).  Arm fields arrive with the
  // E67 completion; hits fire on a fetch or a CPU memory transaction and
  // abort the watched instruction.
  logic        dbg_fetch_armed_q;
  logic        dbg_mem_armed_q;
  logic [1:0]  dbg_mem_mode_q;
  logic [14:0] dbg_fetch_addr_q;
  logic [14:0] dbg_mem_addr_q;
  logic [14:0] dbg_fetch_cont_q;
  logic [14:0] dbg_mem_cont_q;
  logic [14:0] dbg_prev_abort_q;
  logic        dbg_pending_q;
  logic [14:0] dbg_pending_addr_q;

  logic        dbg_txn_valid;
  logic        dbg_txn_write;
  logic [14:0] dbg_txn_addr;
  logic        dbg_fetch_hit;
  logic        dbg_mem_hit;
  logic        dbg_abort;
  logic [14:0] dbg_abort_addr;
  logic        dbg_hold_c_active;

  // The fetch half is live while IDLE; once PVR captures W, all later phases
  // decode the latched instruction even though K/H already points at the next
  // half-word.
  assign fetch_half = h_o ? fetch_data_i[23:0] : fetch_data_i[47:24];
  assign half_word = (stage_o == ST_IDLE) ? fetch_half : w_q;
  assign opcode = opcode_of(half_word);
  assign ea_field = address_of(half_word);
  assign reg_field = half_word[23:20];
  assign opcode_o = opcode;

  // Read view with a real M0=0 entry, so variable indexing never goes out of
  // bounds and the M0 rule is visible in one place.
  assign m_read[0] = 15'd0;
  for (genvar j = 1; j <= 15; j++) begin : gen_m_read
    assign m_read[j] = m_regs[j];
    assign m_regs[j] = m_flat[(j-1)*15 +: 15];
  end

  // C/ApplyC modifies the instruction address field before stack pop and
  // effective-address formation, matching C# BeginFetchedInstruction.
  assign c_applied_addr = ea_field + (c_active_o ? c_o : 15'd0);

  besm6_decoder u_decoder (
    .opcode_i(opcode),
    .privileged_i(privileged_eff),
    .valid_o(d_valid),
    .unsupported_o(d_unsupported),
    .trap_o(d_trap),
    .halted_o(d_halted),
    .privileged_o(d_privileged),
    .extracode_o(d_extracode),
    .write_memory_o(d_write_memory),
    .write_a_o(d_write_a),
    .write_y_o(d_write_y),
    .write_r_o(d_write_r),
    .write_m_o(d_write_m),
    .write_c_o(d_write_c),
    .m_target_from_eff_o(d_m_target_from_eff),
    .m_target_from_field_o(d_m_target_from_field),
    .branch_o(d_branch),
    .operand_read_o(d_operand_read_raw),
    .mem_first_write_o(d_mem_first_write),
    .mem_read_o(d_mem_read),
    .read_addr_sel_o(d_read_addr_sel),
    .first_addr_sel_o(d_first_addr_sel),
    .m15_dec_o(d_m15_dec),
    .m15_inc_o(d_m15_inc),
    .stack_load_o(d_stack_load),
    .write_m_extra_o(d_write_m_extra),
    .fp_active_o(d_fp_active),
    .fp_op_o(d_fp_op),
    .alu_op_o(d_alu_op),
    .rmode_o(d_rmode),
    .a_source_o(d_a_source),
    .m_source_o(d_m_source),
    .y_source_o(d_y_source),
    .branch_source_o(d_branch_source)
  );

  // Stack pre-decrement for C# STACK_LOAD_OPS: address field 0 and reg 15.
  assign predec = d_stack_load && (c_applied_addr == 15'd0) &&
                  (reg_field == 4'd15);
  // XTS forms its second operand address after M15 has been incremented
  // (C# BeginSecondXts); the first store still uses the old M15.
  assign m15_au = (opcode == OP_XTS) ? (m_read[15] + 15'd1)
                 : predec ? (m_read[15] - 15'd1) : m_read[15];

  besm6_address_unit u_address (
    .ea_field_i(ea_field),
    .reg_i(reg_field),
    .m1_i(m_regs[1]),  .m2_i(m_regs[2]),  .m3_i(m_regs[3]),
    .m4_i(m_regs[4]),  .m5_i(m_regs[5]),  .m6_i(m_regs[6]),
    .m7_i(m_regs[7]),  .m8_i(m_regs[8]),  .m9_i(m_regs[9]),
    .m10_i(m_regs[10]), .m11_i(m_regs[11]), .m12_i(m_regs[12]),
    .m13_i(m_regs[13]), .m14_i(m_regs[14]), .m15_i(m15_au),
    .c_i(c_o),
    .c_active_i(c_active_o),
    .effective_addr_o(effective_addr_o),
    .selected_m_o(selected_m)
  );

  // The CPU only starts the boundary controller.  All service behaviour is
  // outside this module: either an external req/done wrapper or the guest
  // supervisor vector.
  // Guest-vector address for the late external decision.  *20/*21 keep their
  // fixed CPU-owned vectors; every other accepted opcode uses 0x140+opcode.
  function automatic logic [8:0] ext_vector_for(input logic [6:0] op);
    if (op == OP_S20)
      ext_vector_for = EX_VECTOR_20;
    else if (op == OP_S21)
      ext_vector_for = EX_VECTOR_21;
    else
      ext_vector_for = EX_VECTOR_BASE + {2'b00, op};
  endfunction

  // A guest IJ executed while the CPU is in a supervisor context is the C#
  // ReturnFromInterrupt operation, not a new extracode vector.  Outside
  // supervisor mode the historical RTL vector behavior is preserved so no
  // existing machine changes behavior.
  assign sup_ret_instr = (opcode == OP_IJ) && privileged_eff;
  assign sup_ret_take = retire_o && sup_ret_instr && !dbg_abort && !fault_i &&
                        !trap_any && !d_halted && !ext_halt && !ext_trap &&
                        !ext_unsupported && !ext_vector_valid_eff;
  assign sup_ret_o = sup_ret_take;
  assign sup_ext_entry = retire_o && d_extracode && ext_vector_valid_eff &&
                         !sup_ret_instr;
  // ReturnFromInterrupt does not form an effective address or read an operand.
  assign d_operand_read = d_operand_read_raw && !sup_ret_instr;

  assign ext_start = izop_o && d_extracode &&
                     !sup_ret_instr;
  assign ext_done_eff = extracode_done_i | ext_done_i;
  assign ext_vector_late = d_extracode && ext_done_i && ext_vector_i;
  assign ext_vector_valid_eff = ext_vector_valid | ext_vector_late |
                                ext_vector_pending_q;
  assign ext_vector_addr_eff = ext_vector_valid ? ext_vector_addr
                              : ext_vector_late ? ext_vector_for(opcode)
                              : ext_vector_pending_addr_q;

  // The wrapper's done/vector answer can precede the retiring edge by one
  // cycle.  Hold it until the owning instruction retires, then consume it.
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      ext_vector_pending_q      <= 1'b0;
      ext_vector_pending_addr_q <= 9'd0;
    end else if (clear_i) begin
      ext_vector_pending_q      <= 1'b0;
      ext_vector_pending_addr_q <= 9'd0;
    end else if (retire_o && ext_vector_valid_eff) begin
      ext_vector_pending_q      <= 1'b0;
      ext_vector_pending_addr_q <= 9'd0;
    end else if (ext_vector_late) begin
      ext_vector_pending_q      <= 1'b1;
      ext_vector_pending_addr_q <= ext_vector_for(opcode);
    end
  end

  besm6_extracode u_extracode (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .start_i(ext_start),
    .retire_i(retire_o),
    .opcode_i(opcode),
    .ea_i(effective_addr_o),
    .a_i(a_o),
    .r_i(r_o),
    .k_i(k_o),
    .h_i(h_o),
    .privileged_i(privileged_eff),
    .native_completion_i(native_completion_i),
    .vector_mode_i(ext_vector_i),
    .ext_done_i(ext_done_eff),
    .ext_a_i(ext_a_i),
    .ext_a_we_i(ext_a_we_i),
    .ext_r_i(ext_r_i),
    .ext_r_we_i(ext_r_we_i),
    .ext_halt_i(ext_halt_i),
    .ext_trap_i(ext_trap_i),
    .busy_o(ext_busy),
    .done_o(ext_done),
    .req_o(ext_req),
    .opcode_o(ext_opcode_o),
    .ea_o(ext_ea_o),
    .m14_o(ext_m14_o),
    .a_o(ext_a_o),
    .r_o(ext_r_abi),
    .return_k_o(ext_return_k_o),
    .return_h_o(ext_return_h_o),
    .supervisor_o(ext_supervisor_o),
    .privileged_o(ext_privileged_o),
    .vector_valid_o(ext_vector_valid),
    .vector_addr_o(ext_vector_addr),
    .halt_o(ext_halt),
    .trap_o(ext_trap),
    .unsupported_o(ext_unsupported),
    .a_result_o(ext_a_result),
    .a_we_o(ext_a_we),
    .r_result_o(ext_r_result),
    .r_we_o(ext_r_we),
    .m14_we_o(ext_m14_we)
  );

  // The CPU runs supervisor-privileged while a guest handler is active:
  // C# Mode is Extracode after EnterExtracode and Interrupt after
  // EnterExternal/EnterInternal.  privileged_i remains the incoming
  // environment bit and is restored unchanged when IJ returns.
  assign privileged_eff = privileged_i || irq_active_q ||
                          (sup_mode != 2'd0);

  // Supervisor status-register forms (VTM/UTM with reg=0) update PSW bits
  // БлП|БлЗ|БлПр (0o2003) from the address/effective address, exactly like
  // SIMH besm6_cpu.c cases 0240/0250.  They are a *read-modify-write* of
  // M[021], not an unsupported/trapping form.  The ordinary M write target
  // for these forms is M0 (constant zero), so redirecting that write to M17
  // is conflict-free and preserves the single PSW owner in besm6_arch_regs.
  assign psw_reg0_form = privileged_eff &&
      (reg_field == 4'd0) && (opcode == OP_VTM || opcode == OP_UTM);
  assign trap_any = d_trap;
  assign psw_reg0_next = (psw_arch & ~15'h0403) |
                         (effective_addr_o & 15'h0403);

  // ------------------------------------------------------------------
  // Native interrupt entry/return.
  //
  // Priority at RETIRE (highest first): debug abort, halt/trap/fault and
  // extracode/debug supervisor transfers, IJ return from an active
  // supervisor context, then IRQ entry.  A blocked cause keeps irq_pending_q
  // set, so the level is never silently dropped and is retried at the next
  // RETIRE.  The edge detector also prevents a level held through the
  // acknowledge from entering twice.
  // ------------------------------------------------------------------
  assign irq_block = psw_arch[10] ||
                     dbg_abort || dbg_pending_q || d_halted || fault_i ||
                     trap_any || ext_halt || ext_trap || ext_unsupported ||
                     (d_extracode && ext_vector_valid_eff) || sup_ret_take;

  // C# ReturnFromInterrupt handles IJ in any supervisor mode.  The saved K/H/
  // ApplyC/mode/flags update lives in besm6_arch_regs.
  assign irq_ret_take = sup_ret_take;
  assign irq_take = irq_pending_q && retire_o && !irq_block &&
                    !irq_ret_take;

  assign irq_ack_o         = irq_ack_q;
  assign irq_return_k_o    = irq_return_k_q;
  assign irq_return_h_o    = irq_return_h_q;
  assign irq_supervisor_o  = irq_active_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      irq_level_q          <= 1'b0;
      irq_pending_q        <= 1'b0;
      irq_ack_q            <= 1'b0;
      irq_active_q         <= 1'b0;
      irq_return_k_q       <= 15'd0;
      irq_return_h_q       <= 1'b0;
      irq_return_c_active_q <= 1'b0;
    end else if (clear_i) begin
      irq_level_q          <= 1'b0;
      irq_pending_q        <= 1'b0;
      irq_ack_q            <= 1'b0;
      irq_active_q         <= 1'b0;
      irq_return_k_q       <= 15'd0;
      irq_return_h_q       <= 1'b0;
      irq_return_c_active_q <= 1'b0;
    end else begin
      // Sticky level capture: only a new 0->1 edge can re-arm a cause.  The
      // external controller clears its own pending bit on irq_ack_o, so a
      // held source must not create a second CPU entry here.
      irq_level_q <= irq_i;
      if (irq_take) begin
        // C# EnterExternal saves the current K and flags, then jumps to the
        // vector with H=0 and ApplyC cleared (applied by besm6_arch_regs).
        irq_pending_q        <= 1'b0;
        irq_ack_q            <= 1'b1;
        irq_active_q         <= 1'b1;
        irq_return_k_q       <= k_o;
        irq_return_h_q       <= h_o;
        irq_return_c_active_q <= c_active_o;
      end

      // A fresh edge on the same accepting cycle re-arms the pending bit for
      // the next RETIRE; it wins over the acknowledgement of the old cause.
      if (irq_i && !irq_level_q)
        irq_pending_q <= 1'b1;
      if (!irq_take) begin
        irq_ack_q <= 1'b0;
        if (irq_ret_take)
          irq_active_q <= 1'b0;  // C# ReturnFromInterrupt
      end
    end
  end

  besm6_control u_control (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .phase_fetch_i(phase_fetch_i),
    .fetch_valid_i(fetch_valid_i),
    .mem_ready_i(spop_ready),
    .mem_write_i(mem_write),
    .op_done_i(op_done),
    .fault_i(fault_i || trap_any),
    .completion_held_i(completion_held_i),
    .ext_busy_i(ext_busy),
    .dbg_abort_i(dbg_abort),
    .valid_i(d_valid),
    .queued_i(!d_unsupported),
    .halted_i(halted_q),
    .stage_o(stage_o),
    .rpk_o(rpk_o),
    .pvr_o(pvr_o),
    .spop_o(spop_o),
    .izop_o(izop_o),
    .retire_o(retire_o),
    .hold_o(hold_o),
    .retired_o(retired_o)
  );

  // ------------------------------------------------------------------
  // Memory transactions.  A normal instruction reads one operand in SPOP.
  // Stack forms suppress that read and issue their own one- or two-step
  // sequence in IZOP (write then read for STX/XTS; write/load for ITS/STI).
  // ------------------------------------------------------------------
  assign mem_w1_addr = d_first_addr_sel ? m_read[15] : effective_addr_o;
  assign sti_target15 = (opcode == OP_STI) &&
                        (effective_addr_o[3:0] == 4'd15);
  assign sti_load_addr = sti_target15 ? a_o[14:0] : (m_read[15] - 15'd1);

  always_comb begin
    if (d_read_addr_sel == RA_M15_MINUS)
      mem_r1_addr = m_read[15] - 15'd1;
    else if (d_read_addr_sel == RA_STI_LOAD)
      mem_r1_addr = sti_load_addr;
    else
      mem_r1_addr = effective_addr_o;
  end

  always_comb begin
    if (d_mem_first_write && d_mem_read)
      mem_steps = 2'd2;
    else if (d_mem_first_write || d_mem_read || d_write_memory)
      mem_steps = 2'd1;
    else
      mem_steps = 2'd0;

    mem_step_valid = 1'b0;
    mem_step_write = 1'b0;
    mem_step_addr = 15'd0;
    if (izop_o) begin
      if (mx_q == 2'd0) begin
        if (d_mem_first_write) begin
          mem_step_valid = 1'b1;
          mem_step_write = 1'b1;
          mem_step_addr = mem_w1_addr;
        end else if (d_mem_read) begin
          mem_step_valid = 1'b1;
          mem_step_write = 1'b0;
          mem_step_addr = mem_r1_addr;
        end else if (d_write_memory) begin
          mem_step_valid = 1'b1;
          mem_step_write = 1'b1;
          mem_step_addr = effective_addr_o;
        end
      end else if (mx_q == 2'd1) begin
        if (d_mem_first_write && d_mem_read) begin
          mem_step_valid = 1'b1;
          mem_step_write = 1'b0;
          mem_step_addr = mem_r1_addr;
        end
      end
    end
  end

  assign mem_read_ack = izop_o && mem_step_valid && !mem_step_write &&
                        mem_ready;

  // ------------------------------------------------------------------
  // Debug-watch checks (C# ProcessorDebugWatch / E67).  A fetch hit is
  // tested at the left half of the watched word; a memory hit is tested on
  // the transaction intent, before the memory-interface address-0 rule and
  // before the request reaches external memory.
  // ------------------------------------------------------------------
  assign dbg_fetch_hit = dbg_fetch_armed_q && rpk_o && phase_fetch_i &&
                         fetch_valid_i && !h_o &&
                         (dbg_fetch_addr_q == k_o);

  always_comb begin
    dbg_txn_valid = 1'b0;
    dbg_txn_write = 1'b0;
    dbg_txn_addr  = 15'd0;
    if (spop_o && d_operand_read) begin
      dbg_txn_valid = 1'b1;
      dbg_txn_write = 1'b0;
      dbg_txn_addr  = effective_addr_o;
    end else if (izop_o && mem_step_valid && !mem_step_gap_q) begin
      dbg_txn_valid = 1'b1;
      dbg_txn_write = mem_step_write;
      dbg_txn_addr  = mem_step_addr;
    end
  end

  assign dbg_mem_hit = dbg_mem_armed_q && dbg_txn_valid &&
                       (dbg_mem_addr_q == dbg_txn_addr) &&
                       (dbg_mem_mode_q == (dbg_txn_write ? 2'd1 : 2'd2));
  assign dbg_abort = dbg_fetch_hit || dbg_mem_hit;
  assign dbg_abort_addr = dbg_fetch_hit ? dbg_fetch_cont_q : dbg_mem_cont_q;

  assign dbg_prev_abort_o  = dbg_prev_abort_q;
  assign dbg_fetch_armed_o = dbg_fetch_armed_q;
  assign dbg_mem_armed_o   = dbg_mem_armed_q;
  assign dbg_mode_o        = dbg_mem_armed_q ? dbg_mem_mode_q : 2'd0;
  assign dbg_watch_addr_o  = dbg_mem_armed_q ? dbg_mem_addr_q
                                             : dbg_fetch_addr_q;
  assign dbg_hit_o         = dbg_abort;
  assign dbg_hit_cont_o    = dbg_abort_addr;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      dbg_fetch_armed_q <= 1'b0;
      dbg_mem_armed_q   <= 1'b0;
      dbg_mem_mode_q    <= 2'd0;
      dbg_fetch_addr_q  <= 15'd0;
      dbg_mem_addr_q    <= 15'd0;
      dbg_fetch_cont_q  <= 15'd0;
      dbg_mem_cont_q    <= 15'd0;
      dbg_prev_abort_q  <= 15'd0;
      dbg_pending_q     <= 1'b0;
      dbg_pending_addr_q <= 15'd0;
    end else if (clear_i) begin
      dbg_fetch_armed_q <= 1'b0;
      dbg_mem_armed_q   <= 1'b0;
      dbg_mem_mode_q    <= 2'd0;
      dbg_fetch_addr_q  <= 15'd0;
      dbg_mem_addr_q    <= 15'd0;
      dbg_fetch_cont_q  <= 15'd0;
      dbg_mem_cont_q    <= 15'd0;
      dbg_prev_abort_q  <= 15'd0;
      dbg_pending_q     <= 1'b0;
      dbg_pending_addr_q <= 15'd0;
    end else begin
      // E67 arm (C# ArmDebugWatch).  The wrapper has already decoded the
      // word; apply the PreviousDebugAbort/cont xfer fallback here where
      // the CPU owns PreviousDebugAbort.
      if (dbg_arm_valid_i && !dbg_pending_q) begin
        dbg_pending_q      <= 1'b1;
        dbg_pending_addr_q <= (dbg_arm_xfer_i != 15'd0) ? dbg_arm_xfer_i :
            (dbg_prev_abort_q != 15'd0) ? dbg_prev_abort_q : dbg_arm_cont_i;
        if (dbg_arm_mode_i == 2'd0) begin
          dbg_fetch_armed_q <= 1'b1;
          dbg_fetch_addr_q  <= dbg_arm_watch_i;
          dbg_fetch_cont_q  <= dbg_arm_cont_i;
        end else begin
          // Modes 1/2 (store/load); the wrapper traps mode 3.
          dbg_mem_armed_q <= 1'b1;
          dbg_mem_mode_q  <= dbg_arm_mode_i;
          dbg_mem_addr_q  <= dbg_arm_watch_i;
          dbg_mem_cont_q  <= dbg_arm_cont_i;
        end
      end

      // One-shot hit: record the continuation as PreviousDebugAbort and
      // disarm before the redirected fetch.
      if (dbg_fetch_hit) begin
        dbg_fetch_armed_q <= 1'b0;
        dbg_prev_abort_q  <= dbg_fetch_cont_q;
      end
      if (dbg_mem_hit) begin
        dbg_mem_armed_q <= 1'b0;
        dbg_prev_abort_q <= dbg_mem_cont_q;
      end

      // The E67 branch to xfer is held until the owning instruction retires.
      if (retire_o && dbg_pending_q)
        dbg_pending_q <= 1'b0;
    end
  end

  // C# MemStore ignores address 0 even for an accepted store.  Suppress the
  // external write while still completing the instruction.  A watchpoint hit
  // suppresses the whole transaction (including the address-0 case).
  assign mem_write = izop_o && mem_step_write && (mem_step_addr != 15'd0) &&
                     !dbg_mem_hit;
  assign mem_req = ((spop_o && d_operand_read) ||
                     (izop_o && mem_step_valid && !mem_step_gap_q)) && !dbg_mem_hit;
  assign mem_req_o = mem_req;
  assign mem_write_o = mem_write;
  assign mem_addr_o = (spop_o && d_operand_read) ? effective_addr_o
                                                 : mem_step_addr;
  assign mem_wdata_o = a_o;

  // SPOP completes after the operand handshake, or immediately when the
  // instruction has no memory operand.
  assign spop_ready = mem_ready || !d_operand_read;

  always_comb begin
    if (mem_steps == 2'd0)
      op_done = 1'b1;
    else if (!mem_step_valid)
      op_done = 1'b1;
    else
      op_done = mem_ready && (mx_q == (mem_steps - 2'd1));
  end

  // Micro-step index inside IZOP.  It resets outside ACTIVE so a new
  // instruction always starts at transaction 0.
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      mx_q <= 2'd0;
      mem_step_gap_q <= 1'b0;
    end else if (clear_i) begin
      mx_q <= 2'd0;
      mem_step_gap_q <= 1'b0;
    end else if (!izop_o) begin
      mx_q <= 2'd0;
      mem_step_gap_q <= 1'b0;
    end else begin
      // The bus treats a held request as one transaction.  Drop req for a
      // full cycle between the write and read of a two-step stack form.
      mem_step_gap_q <= mem_step_valid && mem_ready &&
                        (mx_q != (mem_steps - 2'd1));
      if (mem_step_valid && mem_ready)
        mx_q <= mx_q + 2'd1;
    end
  end

  besm6_memory_if u_memory (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .req_i(mem_req),
    .write_i(mem_write),
    .addr_i(mem_addr_o),
    .wdata_i(a_o),
    .ext_ready_i(ext_mem_ready_i),
    .ext_rdata_i(ext_mem_rdata_i),
    .ready_o(mem_ready),
    .rdata_o(operand_from_mem),
    .store_word_o(store_word_o),
    .store_buffer_flat_o(store_buffer_flat_o)
  );

  // Operand word is latched when the read handshake completes, both in SPOP
  // and in the second IZOP transaction of the stack forms.  The ALU/FPU are
  // combinational and publish only at RETIRE.
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      operand_q <= 48'd0;
    end else if (clear_i) begin
      operand_q <= 48'd0;
    end else if ((spop_o && d_operand_read && mem_ready) || mem_read_ack) begin
      operand_q <= operand_from_mem;
    end
  end

  besm6_alu u_alu (
    .a_i({4'b0000, a_o}),
    .b_i({4'b0000, operand_q}),
    .carry_in_i(1'b0),
    .op_i(d_alu_op),
    .result_o(alu_result),
    .carry_o(alu_carry),
    .zero_o(alu_zero),
    .negative_o(alu_negative),
    .unsupported_o(alu_unsupported)
  );

  // Combinational CPU floating block (pure functions, no extra instance).
  // C# updates R before executing a+x/a*x/e+x/...; RTE uses the incoming mode
  // and only sets logical afterwards.  YTA never changes R.
  logic [5:0] fpu_r;
  always_comb begin
    unique case (d_rmode)
      RS_LOG:  fpu_r = (r_o & 6'b100011) | 6'b000100;
      RS_ADD:  fpu_r = (r_o & 6'b100011) | 6'b010000;
      RS_MULT: fpu_r = (r_o & 6'b100011) | 6'b001000;
      default: fpu_r = r_o;
    endcase
    if (opcode == OP_RTE)
      fpu_r = r_o;
  end
  assign fpu_res = fpu_exec(d_fp_op, a_o, operand_q, fpu_r, y_o,
                            effective_addr_o);

  // C# NormalizationAndRounding throws "Arithmetic overflow" after publishing
  // A/Y; ComputeDivide throws "Division by zero" before publishing.  The CPU
  // detects both at RETIRE.  Without a pending intercept the existing data-path
  // result is left unchanged (this task does not add a separate arithmetic
  // fault vector); with a pending intercept the fault takes the supervised
  // redirect below.
  assign intercept_div_zero = d_fp_active && (d_fp_op == FPU_DIV) &&
      (((operand_q ^ (operand_q << 1)) & 48'h0000010000000000) == 48'd0);
  assign intercept_overflow = d_fp_active && fpu_res[96];
  assign intercept_cond = intercept_pending_q &&
                          (intercept_div_zero || intercept_overflow);
  // A debug-watch abort cancels the instruction before publication and owns
  // the redirect, so it wins.  A synchronous arithmetic intercept otherwise
  // wins over the normal branch at this RETIRE.
  assign intercept_take = retire_o && intercept_cond && !dbg_abort;
  assign intercept_pending_o = intercept_pending_q;
  assign intercept_taken_o = intercept_take;

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      intercept_pending_q <= 1'b0;
    else if (clear_i)
      intercept_pending_q <= 1'b0;
    else if (xc_intercept_set_i)
      intercept_pending_q <= 1'b1;
    else if (intercept_take)
      intercept_pending_q <= 1'b0;
  end

  // Branch conditions use registered architectural state.  UZA/U1A select
  // their zero/one definition from the R mode bits, matching floating.py
  // (additive tests bit 40, multiplicative bit 47).
  always_comb begin
    branch_take = 1'b0;
    if (d_branch) begin
      unique case (opcode)
        OP_UJ, OP_VJM: branch_take = 1'b1;
        OP_UZA: begin
          if (r_o[4])       branch_take = ~a_o[40];  // additive
          else if (r_o[3])  branch_take = a_o[47];   // multiplicative
          else if (r_o[2])  branch_take = (a_o == 48'd0);
          else              branch_take = 1'b0;
        end
        OP_U1A: begin
          if (r_o[4])       branch_take = a_o[40];
          else if (r_o[3])  branch_take = ~a_o[47];
          else if (r_o[2])  branch_take = (a_o != 48'd0);
          else              branch_take = 1'b0;
        end
        OP_VZM, OP_S36: branch_take = (selected_m == 15'd0);
        OP_V1M, OP_VLM: branch_take = (selected_m != 15'd0);
        default:        branch_take = 1'b0;
      endcase
    end

    unique case (d_branch_source)
      BS_EFFECTIVE: branch_addr = effective_addr_o;
      // C# applies ModifiedInstructionAddress (addr + C when ApplyC) before
      // every control/index command, including address-field branches.
      BS_FIELD:     branch_addr = c_applied_addr;
      BS_MEMORY:    branch_addr = operand_q[14:0];
      default:      branch_addr = effective_addr_o;
    endcase
  end

  always_comb begin
    m_reg_val = m_read[reg_field];
    m_target_val = m_read[d_m_target_from_field ? c_applied_addr[3:0]
                                                    : effective_addr_o[3:0]];

    a_next = alu_result[47:0];
    unique case (d_a_source)
      AS_ALU:      a_next = alu_result[47:0];
      AS_MEMORY:   a_next = operand_q;
      AS_INDEX_M:  a_next = {33'd0, selected_m};
      AS_Y:        a_next = y_o;
      AS_A_HOLD:   a_next = a_o;
      AS_R:        a_next = {42'b0, r_o};
      AS_M_EA:     a_next = {33'd0, m_read[effective_addr_o[3:0]]};
      AS_FPU:      a_next = fpu_res[47:0];
      default:     a_next = alu_result[47:0];
    endcase

    // Extracode results arrive only through the clean external bus and are
    // published on RETIRE, never by the decoder or a hidden service.
    if (d_extracode && ext_a_we) begin
      a_next = ext_a_result;
    end

    unique case (d_y_source)
      YS_ALU:  y_next = alu_result[47:0];
      YS_A:    y_next = a_o;
      YS_ZERO: y_next = 48'd0;
      YS_FPU:  y_next = fpu_res[95:48];
      default: y_next = y_o;
    endcase

    // XTR and NTR are the two mode-register owners: XTR takes R from the
    // memory word bits 46:41; NTR takes R from the C-applied address field.
    r_next = r_o;
    if (opcode == OP_XTR) begin
      r_next = operand_q[46:41];
    end else if (opcode == OP_NTR) begin
      r_next = c_applied_addr[5:0];
    end else begin
      unique case (d_rmode)
        RS_LOG:  r_next = (r_o & 6'b100011) | 6'b000100;
        RS_ADD:  r_next = (r_o & 6'b100011) | 6'b010000;
        RS_MULT: r_next = (r_o & 6'b100011) | 6'b001000;
        default: r_next = r_o;
      endcase
    end
    if (d_extracode && ext_r_we) begin
      r_next = ext_r_result;
      // Ordinary extracodes finish with C# SetLogical(), preserving the
      // non-mode R flags (NormDisable/RoundDisable/OvfDisable).
      if (ext_logical_r) begin
        r_next = (ext_r_result & 6'b100011) | 6'b000100;
      end
    end

    c_value = (opcode == OP_WTC) ? operand_q[14:0] : effective_addr_o;
    c_next = c_value;

    if (d_extracode && ext_m14_we) begin
      m_write_addr = 4'd14;
    end else if (d_m15_dec || d_m15_inc || opcode == OP_STI || predec) begin
      m_write_addr = 4'd15;
    end else if (d_m_target_from_eff) begin
      m_write_addr = effective_addr_o[3:0];
    end else if (d_m_target_from_field) begin
      m_write_addr = c_applied_addr[3:0];
    end else begin
      m_write_addr = reg_field;
    end

    unique case (d_m_source)
      MS_ZERO:     m_next = 15'd0;
      // VTM/V1M/etc. address fields obey the architectural ApplyC rule
      // (C# ModifiedInstructionAddress, SIMH addr = ADDR(addr + M[MOD]) at
      // the top of cpu_one_inst).  The OS Dubna 0o1363 VTM 0(17) must copy
      // the WTC-installed C into M17 so V1M 01376(17) takes the 0o1376
      // context-save path.  The old "raw field" exception was a workaround
      // for a premature 0o75142 path; the IJ/IRET-privilege fix is the real
      // owner of that symptom.
      MS_FIELD:    m_next = c_applied_addr;
      MS_EFF:      m_next = effective_addr_o;
      MS_A_LOW:    m_next = a_o[14:0];
      MS_INDEX_M:  m_next = selected_m;
      MS_M_REG:    m_next = m_reg_val;
      MS_M_TARGET: m_next = m_target_val;
      MS_M_PLUS_M: m_next = m_target_val + m_reg_val;
      // C# VJM saves K + (rightHalf ? 1 : 0) after advancing the half.
      MS_PC:       m_next = k_o + {14'd0, h_o};
      MS_M_PLUS_1: m_next = selected_m + 15'd1;
      default:     m_next = 15'd0;
    endcase

    // Stack-form M publications.
    if (d_m15_dec) begin
      m_next = m_read[15] - 15'd1;
    end else if (d_m15_inc) begin
      m_next = m_read[15] + 15'd1;
    end else if (opcode == OP_STI) begin
      m_next = sti_target15 ? a_o[14:0] : (m_read[15] - 15'd1);
    end else if (predec) begin
      m_next = m_read[15] - 15'd1;
    end

    // M14 = effective address for every accepted extracode.
    if (d_extracode && ext_m14_we) begin
      m_next = ext_m14_o;
    end
  end

  // ATX increments M[reg] only for the architectural stack form addr=0/reg=15.
  // VLM increments M[reg] only when its branch condition is true.
  assign atx_stack = (opcode == OP_ATX) &&
                     (c_applied_addr == 15'd0) && (reg_field == 4'd15);
  assign m_write_en = (d_write_m &&
                       ((opcode != OP_ATX) || atx_stack) &&
                       ((opcode != OP_VLM) || branch_take)) ||
                      predec ||
                      (d_extracode && ext_m14_we);

  // STI publishes M[eff&15] through the second M write port; target 15 is the
  // same cell as the primary M15 write and is handled by the primary port.
  assign m_write_b_en = (opcode == OP_STI) && d_write_m_extra &&
                        !sti_target15;
  assign m_write_b_addr = effective_addr_o[3:0];
  assign m_write_b_next = a_o[14:0];

  // Guest supervisor vector transfer wins over the decoder branch at RETIRE.
  // A left-half extracode (H already advanced to 1) consumes the whole word.
  // The E67 debug branch (dbg_pending_q) targets xfer and also wins over the
  // sequential half advance.
  // SIMH besm6_cpu.c groups only the guest extracodes э50..э77 (octal 050..077)
  // and the long-address э20/э21 (octal 0200/0210) under `stop_as_extracode`:
  // they trap to 0o500 and resume at the *next word*.  Every other extracode
  // (002 mod, 032 ext, 033 s33, 046/047, and IJ=0o112/iret) is an ordinary
  // half-word instruction that resumes at the right half.  Never skip those.
  assign ext_skip_half = d_extracode && h_o &&
                         (((opcode >= OP_S50) && (opcode <= OP_S77)) ||
                          (opcode == OP_S20) || (opcode == OP_S21));
  assign ext_logical_r = (opcode >= OP_S50) && (opcode <= OP_S77);
  // E67 arming keeps C/ApplyC: hold ApplyC across the E67 RETIRE.
  assign dbg_hold_c_active = d_extracode && (opcode == OP_S67);
  assign ext_branch = (d_extracode && ext_vector_valid_eff) || dbg_pending_q;
  assign branch_take_final = branch_take || ext_branch;
  assign branch_addr_final = (d_extracode && ext_vector_valid_eff)
                             ? {6'b000000, ext_vector_addr_eff}
                             : dbg_pending_q ? dbg_pending_addr_q
                                             : branch_addr;

  // UTC/WTC leave C untouched when the new value is zero; ApplyC is consumed
  // by the next instruction in all cases except an E67 arm, which preserves it.
  assign c_write_en = d_write_c &&
                      ((opcode != OP_UTC && opcode != OP_WTC) ||
                       (c_value != 15'd0));

  besm6_arch_regs u_regs (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .boot_load_i(boot_load_i),
    .boot_k_i(boot_k_i),
    .boot_h_i(boot_h_i),
    .fetch_capture_i(pvr_o),
    .retire_i(retire_o),
    .w_i(fetch_half),
    .ea_field_i(ea_field),
    .reg_i(reg_field),
    .a_next_i(a_next),
    .y_next_i(y_next),
    .r_next_i(r_next),
    .c_next_i(c_next),
    .m_next_i(psw_reg0_form ? psw_reg0_next : m_next),
    .m_write_addr_i(psw_reg0_form ? 5'd17 : {1'b0, m_write_addr}),
    .m_write_i(m_write_en || psw_reg0_form),
    .m_next_b_i(m_write_b_next),
    .m_write_addr_b_i({1'b0, m_write_b_addr}),
    .m_write_b_i(m_write_b_en),
    // Div-zero is the one arithmetic fault C# throws before publishing, so
    // suppress A/Y for that intercept.  Overflow already has its saturated
    // A/Y result, matching the C# publish-then-throw order.
    .write_a_i((d_write_a && !(intercept_take && intercept_div_zero)) ||
               (d_extracode && ext_a_we)),
    .write_y_i(d_write_y && !(intercept_take && intercept_div_zero)),
    .write_r_i(d_write_r || (d_extracode && ext_r_we)),
    .write_c_i(c_write_en),
    .branch_take_i(branch_take_final),
    .branch_addr_i(branch_addr_final),
    .ext_skip_half_i(ext_skip_half),
    .intercept_take_i(intercept_take),
    .intercept_addr_i(INTERCEPT_ADDR),
    .dbg_abort_i(dbg_abort),
    .dbg_abort_addr_i(dbg_abort_addr),
    .dbg_hold_c_active_i(dbg_hold_c_active),
    .irq_take_i(irq_take),
    .irq_vector_i(irq_vector_i),
    .sup_ext_entry_i(sup_ext_entry),
    .sup_ret_take_i(sup_ret_take),
    .sup_ret_reg_i(reg_field),
    .psw_next_i(psw_next_i),
    .psw_we_i(psw_we_i),
    // The golden core keeps the legacy PSW reset image and leaves the native
    // internal-fault trap entry off; the pipeline core drives these.  Connect
    // them to their declared defaults so the instance port set matches the
    // module (and the source-level contract check stays exact).
    .psw_reset_i(15'h200F),
    .fault_entry_i(1'b0),
    .fault_vector_i(15'o500),
    .fault_return_k_i(15'd0),
    .fault_flags_i(15'd0),
    .sup_mode_o(sup_mode),
    .sup_saved_flags_o(sup_saved_flags),
    .sup_m26_o(sup_m26),
    .sup_m27_o(sup_m27),
    .sup_status_o(sup_status),
    .psw_o(psw_arch),
    .a_o(a_o),
    .y_o(y_o),
    .r_o(r_o),
    .k_o(k_o),
    .h_o(h_o),
    .c_o(c_o),
    .c_active_o(c_active_o),
    .ea_o(ea_o),
    .w_o(w_q),
    .reg_observed_o(),
    .m_flat_o(m_flat),
    .m_hi_flat_o()
  );

  // Halt the machine for STOP or for an extracode halt/trap/unsupported
  // terminal boundary.  Latch trap/unsupported so the signal stays visible
  // after the boundary controller releases EX_DONE.
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      halted_q <= 1'b0;
      trap_latched_q <= 1'b0;
      unsupported_latched_q <= 1'b0;
    end else if (clear_i) begin
      halted_q <= 1'b0;
      trap_latched_q <= 1'b0;
      unsupported_latched_q <= 1'b0;
    end else begin
      if (retire_o && (d_halted || ext_halt || ext_trap || ext_unsupported)) begin
        halted_q <= 1'b1;
      end
      if (retire_o && (trap_any || fault_i || ext_trap)) begin
        trap_latched_q <= 1'b1;
      end
      if (retire_o && (d_unsupported || ext_unsupported)) begin
        unsupported_latched_q <= 1'b1;
      end
    end
  end

  assign fetch_addr_o = k_o;
  assign m_flat_o = m_flat;

  // Clean CPU-side extracode bus.
  assign ext_req_o = ext_req;
  assign ext_busy_o = ext_busy;
  assign ext_done_o = ext_done;
  assign ext_vector_valid_o = ext_vector_valid_eff;
  assign ext_vector_addr_o = ext_vector_addr_eff;

  // Native supervisor-return observability.  sup_ret_o is asserted for the
  // same RETIRE cycle that restores K/H/ApplyC/mode/flags.
  assign sup_mode_o        = sup_mode;
  assign sup_saved_flags_o = sup_saved_flags;
  assign sup_m26_o         = sup_m26;
  assign sup_m27_o         = sup_m27;
  assign sup_status_o      = sup_status;

  // Compatibility aliases for the existing smoke harness.
  assign extracode_req_o = ext_req;

  assign valid_o = d_valid && !halted_q;
  assign unsupported_o = d_unsupported || ext_unsupported || unsupported_latched_q;
  assign trap_o = trap_any || fault_i || ext_trap || trap_latched_q;
  assign halted_o = halted_q;

endmodule

`endif  // BESM6_CORE_SV
