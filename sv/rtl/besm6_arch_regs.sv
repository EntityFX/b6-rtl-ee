// Single storage owner for the architectural registers.  C/M16 is one cell,
// M0 has no storage, and all result publications happen on the RETIRE strobe.
//
// Fetch and execution are separate: PVR captures W and advances K/H to the
// next sequential half-word; RETIRE applies an optional branch by overriding
// K/H with the branch target.  This matches the C# order (advance K/H before
// execution, branch at the end of the instruction).
`ifndef BESM6_ARCH_REGS_SV
`define BESM6_ARCH_REGS_SV

module besm6_arch_regs (
  input  logic                     clk,
  input  logic                     rst,
  input  logic                     clear_i,
  input  logic                     boot_load_i,      // K/H bootstrap
  input  logic [14:0]              boot_k_i,
  input  logic                     boot_h_i,
  input  logic                     fetch_capture_i,  // PVR
  input  logic                     retire_i,         // RETIRE

  input  logic [23:0]              w_i,
  input  logic [14:0]              ea_field_i,
  input  logic [3:0]               reg_i,

  input  logic [47:0]              a_next_i,
  input  logic [47:0]              y_next_i,
  input  logic [5:0]               r_next_i,
  input  logic [14:0]              c_next_i,
  input  logic [14:0]              m_next_i,
  input  logic [3:0]               m_write_addr_i,
  input  logic                     m_write_i,
  // Second M write port: STI publishes M15 (pop) and M[eff&15] in one RETIRE.
  input  logic [14:0]              m_next_b_i,
  input  logic [3:0]               m_write_addr_b_i,
  input  logic                     m_write_b_i,
  input  logic                     write_a_i,
  input  logic                     write_y_i,
  input  logic                     write_r_i,
  input  logic                     write_c_i,
  input  logic                     branch_take_i,
  input  logic [14:0]              branch_addr_i,
  // C# ExtracodeInstructionExecutor consumes the whole word: a left-half
  // extracode skips the right half (K+1, H=0) after execution.
  input  logic                     ext_skip_half_i,
  // C# Processor.Intercept: a pending arithmetic intercept redirects K to
  // InterceptAddress with H=0, C=0 and ApplyC=0.  A/Y publication for the
  // faulting instruction is decided by the core (overflow keeps the published
  // saturation; div-zero suppresses it) and happens in the same RETIRE.
  input  logic                     intercept_take_i,
  input  logic [14:0]              intercept_addr_i,
  // Debug-watch abort: redirect to K=cont/H=0 and clear C/ApplyC without
  // capturing or retiring the watched instruction (C# DebugFire).
  input  logic                     dbg_abort_i,
  input  logic [14:0]              dbg_abort_addr_i,
  // E67 arming leaves C and ApplyC untouched (C# ArmDebugWatch does not clear
  // them), and this holds ApplyC across the E67 RETIRE instead of consuming it.
  input  logic                     dbg_hold_apply_c_i,
  // Native IRQ entry/return.  EnterExternal (C# SupervisorControl) sets
  // K=vector, H=0 and clears ApplyC; ReturnFromInterrupt restores the saved
  // K/H/ApplyC.  Both are applied at RETIRE and win over a normal branch.
  input  logic                     irq_take_i,
  input  logic [8:0]               irq_vector_i,
  input  logic                     irq_ret_take_i,
  input  logic [14:0]              irq_ret_k_i,
  input  logic                     irq_ret_h_i,
  input  logic                     irq_ret_apply_c_i,

  output logic [47:0]              a_o,
  output logic [47:0]              y_o,
  output logic [5:0]               r_o,
  output logic [14:0]              k_o,
  output logic                     h_o,
  output logic [14:0]              c_o,
  output logic                     apply_c_o,
  output logic [14:0]              ea_o,
  output logic [23:0]              w_o,
  output logic [3:0]               reg_observed_o,
  output logic [224:0]             m_flat_o
);
  import besm6_pkg::*;

  logic [14:0] k_sequential;
  logic [14:0] m_q [1:15];
  genvar mi;

  // Icarus Verilog 12 does not support unpacked-array module ports.  Export a
  // flat packed image and keep the internal array as the state owner.
  for (mi = 1; mi <= 15; mi++) begin : gen_m_flat
    assign m_flat_o[(mi-1)*15 +: 15] = m_q[mi];
  end

  // If the current instruction is in the right half (H=1), the next half-word
  // is in the next word; otherwise it is the left half of the same word.
  assign k_sequential = h_o ? (k_o + 15'd1) : k_o;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      a_o <= 48'd0;
      y_o <= 48'd0;
      r_o <= 6'd0;
      k_o <= 15'd0;
      h_o <= 1'b0;
      c_o <= 15'd0;
      apply_c_o <= 1'b0;
      ea_o <= 15'd0;
      w_o <= 24'd0;
      reg_observed_o <= 4'd0;
      for (int i = 1; i <= 15; i++) m_q[i] <= 15'd0;
    end else if (clear_i) begin
      // Clear dominates fetch, retire and hold, matching C# ResolveNext.
      a_o <= 48'd0;
      y_o <= 48'd0;
      r_o <= 6'd0;
      k_o <= 15'd0;
      h_o <= 1'b0;
      c_o <= 15'd0;
      apply_c_o <= 1'b0;
      ea_o <= 15'd0;
      w_o <= 24'd0;
      reg_observed_o <= 4'd0;
      for (int i = 1; i <= 15; i++) m_q[i] <= 15'd0;
    end else if (dbg_abort_i) begin
      // A debug-watch hit aborts the watched instruction: C# DebugFire sets
      // K=cont, IsRightHalf=false, ApplyC=false and C=0; no register or
      // memory publication and no retire occur.
      k_o <= dbg_abort_addr_i;
      h_o <= 1'b0;
      c_o <= 15'd0;
      apply_c_o <= 1'b0;
    end else if (boot_load_i) begin
      // Bootstrap port: set the first K/H without a host write into the CPU.
      k_o <= boot_k_i;
      h_o <= boot_h_i;
      w_o <= 24'd0;
      ea_o <= 15'd0;
      reg_observed_o <= 4'd0;
    end else begin
      if (fetch_capture_i) begin
        w_o <= w_i;
        k_o <= k_sequential;
        h_o <= ~h_o;
        ea_o <= ea_field_i;
        reg_observed_o <= reg_i;
      end

      if (retire_i) begin
        if (write_a_i) a_o <= a_next_i;
        if (write_y_i) y_o <= y_next_i;
        if (write_r_i) r_o <= r_next_i;
        if (write_c_i) c_o <= c_next_i;
        if (m_write_i && m_write_addr_i != 4'd0) begin
          m_q[m_write_addr_i] <= m_next_i;
        end
        if (m_write_b_i && m_write_addr_b_i != 4'd0) begin
          m_q[m_write_addr_b_i] <= m_next_b_i;
        end

        // ApplyC modifies exactly the next fetched instruction and is then
        // consumed.  A new C installation re-arms it on this same edge.  E67
        // arming is the documented exception: it leaves ApplyC in place.  IRQ
        // entry clears it (EnterExternal), IRQ return restores the saved bit.
        // A synchronous arithmetic intercept has priority over IRQ entry and
        // clears ApplyC (C# Intercept sets ApplyC=false).
        if (intercept_take_i) begin
          apply_c_o <= 1'b0;
        end else if (irq_take_i) begin
          apply_c_o <= 1'b0;
        end else if (irq_ret_take_i) begin
          apply_c_o <= irq_ret_apply_c_i;
        end else if (!dbg_hold_apply_c_i) begin
          apply_c_o <= write_c_i;
        end

        // A branch at RETIRE overrides the sequential K/H advance.  Without a
        // branch, a left-half extracode skips the right half of its word.  An
        // arithmetic intercept is a synchronous redirect and wins over IRQ
        // entry/return, the instruction branch and the half skip.  It also
        // clears C, matching C# Processor.Intercept.
        if (intercept_take_i) begin
          k_o <= intercept_addr_i;
          h_o <= 1'b0;
          c_o <= 15'd0;
        end else if (irq_take_i) begin
          k_o <= {6'b000000, irq_vector_i};
          h_o <= 1'b0;
        end else if (irq_ret_take_i) begin
          k_o <= irq_ret_k_i;
          h_o <= irq_ret_h_i;
        end else if (branch_take_i) begin
          k_o <= branch_addr_i;
          h_o <= 1'b0;
        end else if (ext_skip_half_i) begin
          k_o <= k_o + 15'd1;
          h_o <= 1'b0;
        end
      end
    end
  end
endmodule

`endif  // BESM6_ARCH_REGS_SV
