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
  input  logic [4:0]               m_write_addr_i,
  input  logic                     m_write_i,
  // Second M write port: STI publishes M15 (pop) and M[eff] in one RETIRE.
  input  logic [14:0]              m_next_b_i,
  input  logic [4:0]               m_write_addr_b_i,
  input  logic                     m_write_b_i,
  // PSW (M[021]) write policy is owned by the core; 021 can also be written
  // through the M index port by ATI/STI.  SPSW (M[027]) is a normal
  // architectural register here (sup_flags_q): it is read back through the
  // M index port, written by MTJ/ATI/STI, saved on interrupt/extracode entry,
  // and consumed by the IJ return.
  input  logic                     psw_we_i = 1'b0,
  input  logic [14:0]              psw_next_i = 15'd0,
  // Power-on/clear PSW image.  The historical legacy core uses 0o20017
  // (15'h200F, bit 13 set); the OS-facing kernel ABI uses the architectural
  // SIMH image 0o2017 (15'h040F, БлПр at bit 10).  The pipeline selects it from
  // kernel_abi_i; every other instantiation keeps the legacy default.
  input  logic [14:0]              psw_reset_i = 15'h200F,
  output logic [14:0]              psw_o,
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
  input  logic                     dbg_hold_c_active_i,
  // Native supervisor entry/return (C# SupervisorControl).
  //   * irq_take_i: EnterExternal/EnterInternal sets K=vector, H=0, clears
  //     ApplyC, saves the next instruction in M27 and full flags in M23.
  //   * sup_ext_entry_i: EnterExtracode saves the next word in M26 and the
  //     masked flags in M23, then enters Mode=Extracode.
  //   * sup_ret_take_i: IJ restores K from M26/M27 (selected by reg bits 2:0),
  //     H/ApplyC from M23 bits 8/4, mode from M23 bits 3:2, and the M17
  //     address controls from M23 bits 10/1/0.  C is not part of M23 in C#,
  //     so the return deliberately leaves C unchanged.
  // All are applied at RETIRE and win over a normal branch.
  input  logic                     irq_take_i,
  input  logic [8:0]               irq_vector_i,
  input  logic                     sup_ext_entry_i,
  input  logic                     sup_ret_take_i,
  input  logic [3:0]               sup_ret_reg_i,
  // Native internal-fault trap entry (real MMU/002 faults).  This is the
  // architectural "op_int_1" door: K=vector, H=0, C/ApplyC cleared, saved
  // mode from fault_flags_i (bits 3:2), saved return word from
  // fault_return_k_i (the *next* PC), and saved flags from fault_flags_i.
  // It is additive and defaults off, so the golden core and every existing
  // harness are unchanged.  The pipeline core owns the full SPSW image; this
  // block keeps the M23/M27 subset needed by the IJ return.
  input  logic                     fault_entry_i = 1'b0,
  input  logic [14:0]              fault_vector_i = 15'o500,
  input  logic [14:0]              fault_return_k_i = 15'd0,
  input  logic [14:0]              fault_flags_i = 15'd0,

  output logic [1:0]               sup_mode_o,
  output logic [14:0]              sup_saved_flags_o,
  output logic [14:0]              sup_m26_o,
  output logic [14:0]              sup_m27_o,
  output logic [14:0]              sup_status_o,

  output logic [47:0]              a_o,
  output logic [47:0]              y_o,
  output logic [5:0]               r_o,
  output logic [14:0]              k_o,
  output logic                     h_o,
  output logic [14:0]              c_o,
  output logic                     c_active_o,
  output logic [14:0]              ea_o,
  output logic [23:0]              w_o,
  output logic [3:0]               reg_observed_o,
  output logic [224:0]             m_flat_o,
  // Supervisor half of the register file (M16..M31).  M17 is PSW, M23 is the
  // architectural SPSW (sup_flags_q), M26/M27 are ERET/IRET.  Exported
  // separately so the existing 225-bit m_flat_o contract (M1..M15) is
  // unchanged.
  output logic [239:0]             m_hi_flat_o
);
  import besm6_pkg::*;

  logic [14:0] k_sequential;
  logic [14:0] m_q [1:15];
  logic [14:0] m_hi_q [16:31];
  logic [14:0] psw_q;
  genvar mi;

  // Icarus Verilog 12 does not support unpacked-array module ports.  Export a
  // flat packed image and keep the internal array as the state owner.
  for (mi = 1; mi <= 15; mi++) begin : gen_m_flat
    assign m_flat_o[(mi-1)*15 +: 15] = m_q[mi];
  end

  assign psw_o = psw_q;

  // If the current instruction is in the right half (H=1), the next half-word
  // is in the next word; otherwise it is the left half of the same word.
  assign k_sequential = h_o ? (k_o + 15'd1) : k_o;

  // -------------------------------------------------------------------------
  // Saved supervisor state (C# SupervisorControl.SpecialRegisters 23/26/27).
  //
  // The C# reference stores this in the supervisor block, but K/H/C/ApplyC are
  // owned here and the return must update them on the same RETIRE edge, so
  // this block keeps the coherent saved image:
  //
  //   sup_status_q  M17 address-control bits (0x403 subset)
  //   sup_mode_q    SupervisorMode (0=Mathematical, 1=Extracode, 2=Interrupt)
  //   sup_flags_q   M23 saved flags (SavedFlagsMask 0x73F)
  //   sup_m26_q     M26 extracode return word
  //   sup_m27_q     M27 interrupt return word
  //
  // Reset/clear leaves mode=Mathematical and no saved state, preserving the
  // pre-ABI RTL behavior for every machine that never enters a guest handler.
  // -------------------------------------------------------------------------
  localparam logic [1:0]  SUP_MODE_MATHEMATICAL = 2'd0;
  localparam logic [1:0]  SUP_MODE_EXTRACODE    = 2'd1;
  localparam logic [1:0]  SUP_MODE_INTERRUPT    = 2'd2;
  localparam logic [14:0] SUP_ADDRESS_CONTROLS  = 15'h0403;
  // SIMH power-on M[SPSW] (besm6_cpu.c reset): MMAP|PROT disable, Extracode
  // mode, and БлПр set = 0o2007.  The SPSW register must have a sane reset
  // value because IJ restores the PSW from it unconditionally.
  localparam logic [14:0] SUP_FLAGS_RESET      = 15'o2007;

  logic [14:0] sup_status_q;
  logic [1:0]  sup_mode_q;
  logic [14:0] sup_flags_q;
  logic [14:0] sup_m26_q;
  logic [14:0] sup_m27_q;

  logic [14:0] sup_capture_flags;
  logic [14:0] sup_ext_flags;
  logic [14:0] sup_ret_k;
  logic        sup_irq_c_active;

  // C# EnterExternal runs at the boundary before the next instruction, so the
  // saved ApplyC is the bit that this RETIRE installs for the next
  // instruction (write_c_i), not the retiring instruction's stale ApplyC.
  // E67 arming is the documented exception that preserves the old bit.
  assign sup_irq_c_active = dbg_hold_c_active_i ? c_active_o : write_c_i;

  // C# SupervisorControl.CaptureFlags().  H is the pre-RETIRE next-half flag,
  // matching the C# order (the half is advanced before dispatch).  EnterExtracode
  // masks the ApplyC bit, so using the next-instruction ApplyC here is exact
  // for the IRQ case and irrelevant for the extracode case.
  always_comb begin
    sup_capture_flags = (sup_status_q & SUP_ADDRESS_CONTROLS) |
                        ({13'd0, sup_mode_q} << 2) |
                        (sup_irq_c_active ? 15'h0010 : 15'd0) |
                        (h_o              ? 15'h0100 : 15'd0);
    // EnterExtracode masks the right-half and ApplyC bits (0x100 | 0x30).
    sup_ext_flags = sup_capture_flags & ~(15'h0100 | 15'h0030);
    // ReturnFromInterrupt selects the return word with reg & 7.
    sup_ret_k = (sup_ret_reg_i[2:0] == 3'd2) ? sup_m26_q :
                (sup_ret_reg_i[2:0] == 3'd3) ? sup_m27_q : 15'd0;
  end

  assign sup_mode_o        = sup_mode_q;
  assign sup_saved_flags_o = sup_flags_q;
  assign sup_m26_o         = sup_m26_q;
  assign sup_m27_o         = sup_m27_q;
  assign sup_status_o      = sup_status_q;

  // Supervisor half of M[].  M17 is PSW, M23 the hardware SPSW, M26/M27
  // ERET/IRET.  The flat image is the read source for the 5-bit supervisor
  // index (ATI/ITA/MTJ/J+M), so 017/027/032/033 are visible to the OS.
  for (mi = 16; mi <= 31; mi++) begin : gen_m_hi_flat
    if (mi == 17)
      assign m_hi_flat_o[(mi-16)*15 +: 15] = psw_q;
    else if (mi == 23)
      assign m_hi_flat_o[(mi-16)*15 +: 15] = sup_flags_q;
    else if (mi == 26)
      assign m_hi_flat_o[(mi-16)*15 +: 15] = sup_m26_q;
    else if (mi == 27)
      assign m_hi_flat_o[(mi-16)*15 +: 15] = sup_m27_q;
    else
      assign m_hi_flat_o[(mi-16)*15 +: 15] = m_hi_q[mi];
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      a_o <= 48'd0;
      y_o <= 48'd0;
      r_o <= 6'd0;
      k_o <= 15'd0;
      h_o <= 1'b0;
      c_o <= 15'd0;
      c_active_o <= 1'b0;
      ea_o <= 15'd0;
      w_o <= 24'd0;
      reg_observed_o <= 4'd0;
      sup_status_q <= 15'd0;
      sup_mode_q   <= SUP_MODE_MATHEMATICAL;
      sup_flags_q  <= SUP_FLAGS_RESET;
      sup_m26_q    <= 15'd0;
      sup_m27_q    <= 15'd0;
      for (int i = 1; i <= 15; i++) m_q[i] <= 15'd0;
      for (int i = 16; i <= 31; i++) m_hi_q[i] <= 15'd0;
    end else if (clear_i) begin
      // Clear dominates fetch, retire and hold, matching C# ResolveNext.
      a_o <= 48'd0;
      y_o <= 48'd0;
      r_o <= 6'd0;
      k_o <= 15'd0;
      h_o <= 1'b0;
      c_o <= 15'd0;
      c_active_o <= 1'b0;
      ea_o <= 15'd0;
      w_o <= 24'd0;
      reg_observed_o <= 4'd0;
      sup_status_q <= 15'd0;
      sup_mode_q   <= SUP_MODE_MATHEMATICAL;
      sup_flags_q  <= SUP_FLAGS_RESET;
      sup_m26_q    <= 15'd0;
      sup_m27_q    <= 15'd0;
      for (int i = 1; i <= 15; i++) m_q[i] <= 15'd0;
      for (int i = 16; i <= 31; i++) m_hi_q[i] <= 15'd0;
    end else if (dbg_abort_i) begin
      // A debug-watch hit aborts the watched instruction: C# DebugFire sets
      // K=cont, IsRightHalf=false, ApplyC=false and C=0; no register or
      // memory publication and no retire occur.
      k_o <= dbg_abort_addr_i;
      h_o <= 1'b0;
      c_o <= 15'd0;
      c_active_o <= 1'b0;
    end else if (fault_entry_i) begin
      // Internal trap entry (op_int_1).  The owning core has already formed
      // the next-instruction return word and the SPSW image; this block only
      // needs to install K/H, clear ApplyC, remember the saved mode/flags and
      // the return word for a later IJ reg=3.  C itself is not part of the
      // hardware interrupt sequence and is left alone.
      k_o <= fault_vector_i;
      h_o <= 1'b0;
      c_active_o <= 1'b0;
      sup_status_q <= sup_status_q | SUP_ADDRESS_CONTROLS;
      sup_mode_q   <= fault_flags_i[3:2];
      sup_flags_q  <= fault_flags_i;
      sup_m27_q    <= fault_return_k_i;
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
        if (m_write_i) begin
          if (m_write_addr_i == 5'd23)
            sup_flags_q <= m_next_i;
          else if (m_write_addr_i == 5'd26)
            sup_m26_q <= m_next_i;
          else if (m_write_addr_i == 5'd27)
            sup_m27_q <= m_next_i;
          else if ((m_write_addr_i != 5'd0) && (m_write_addr_i != 5'd17)) begin
            if (m_write_addr_i < 5'd16)
              m_q[m_write_addr_i[3:0]] <= m_next_i;
              m_q[m_write_addr_i] <= m_next_i;
            else
              m_hi_q[m_write_addr_i] <= m_next_i;
          end
          // M[021] (PSW) is written by the dedicated psw always below.
        end
        if (m_write_b_i) begin
          if (m_write_addr_b_i == 5'd23)
            sup_flags_q <= m_next_b_i;
          else if (m_write_addr_b_i == 5'd26)
            sup_m26_q <= m_next_b_i;
          else if (m_write_addr_b_i == 5'd27)
            sup_m27_q <= m_next_b_i;
          else if ((m_write_addr_b_i != 5'd0) &&
                   (m_write_addr_b_i != 5'd17)) begin
            if (m_write_addr_b_i < 5'd16)
              m_q[m_write_addr_b_i[3:0]] <= m_next_b_i;
            else
              m_hi_q[m_write_addr_b_i] <= m_next_b_i;
          end
        end

        // ApplyC modifies exactly the next fetched instruction and is then
        // consumed.  A new C installation re-arms it on this same edge.  E67
        // arming is the documented exception: it leaves ApplyC in place.  IRQ
        // entry clears it (EnterExternal); IJ restores M23 bit 4.  A
        // synchronous arithmetic intercept has priority over IRQ entry and
        // clears ApplyC (C# Intercept sets ApplyC=false).
        if (intercept_take_i) begin
          c_active_o <= 1'b0;
        end else if (irq_take_i) begin
          c_active_o <= 1'b0;
        end else if (sup_ret_take_i) begin
          c_active_o <= sup_flags_q[4];
        end else if (!dbg_hold_c_active_i) begin
          c_active_o <= write_c_i;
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
        end else if (sup_ret_take_i) begin
          // C# ReturnFromInterrupt: K=M26 for selector 2, M27 for selector 3,
          // zero otherwise; H=M23[8]; ApplyC=M23[4].  C is not restored.
          k_o <= sup_ret_k;
          h_o <= sup_flags_q[8];
        end else if (branch_take_i) begin
          k_o <= branch_addr_i;
          h_o <= 1'b0;
        end else if (ext_skip_half_i) begin
          k_o <= k_o + 15'd1;
          h_o <= 1'b0;
        end

        // Supervisor entry/return saved-state update.  C# order:
        //   EnterExtracode: save M23/M26, then Status |= address controls and
        //                   Mode = Extracode.
        //   EnterExternal:  save M23/M27, then Status |= address controls and
        //                   Mode = Interrupt.
        //   ReturnFromInterrupt: restore address controls, Mode, K/H/ApplyC.
        // irq_take_i and sup_ext_entry_i are mutually exclusive in besm6_core;
        // a return is likewise exclusive with both.
        if (irq_take_i) begin
          sup_status_q <= sup_status_q | SUP_ADDRESS_CONTROLS;
          sup_mode_q   <= SUP_MODE_INTERRUPT;
          sup_flags_q  <= sup_capture_flags;
          // EnterExternal saves the next instruction word (K), not K+1.
          sup_m27_q    <= k_o;
        end else if (sup_ext_entry_i) begin
          sup_status_q <= sup_status_q | SUP_ADDRESS_CONTROLS;
          sup_mode_q   <= SUP_MODE_EXTRACODE;
          sup_flags_q  <= sup_ext_flags;
          // EnterExtracode's return word is the next word: K + H.
          sup_m26_q    <= k_o + {14'd0, h_o};
        end else if (sup_ret_take_i) begin
          sup_status_q <= (sup_status_q & ~SUP_ADDRESS_CONTROLS) |
                          (sup_flags_q & SUP_ADDRESS_CONTROLS);
          sup_mode_q   <= sup_flags_q[3:2];
        end
      end
    end
  end

  // PSW (M[021]) has a single write owner.  The core drives psw_we_i for trap
  // force, IJ return restore, IRQ/extracode force and VTM/UTM/PSW loads; ATI/
  // STI can also write index 017 directly through the M write port.  Reset is
  // the architectural ПСВ image: БлП(0)|БлЗ(1)|ПоП(2)|ПоК(3)|БлПр(10)
  // = 0o2017 (SIMH besm6_cpu.c power-on M[PSW]).  БлПр is bit 10 (0o2000),
  // not bit 13: the address-control mask is 0o2003 = 15'h0403.
  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      psw_q <= psw_reset_i;
    else if (clear_i)
      psw_q <= psw_reset_i;
    else if (psw_we_i)
      psw_q <= psw_next_i;
    else if (retire_i && m_write_i && (m_write_addr_i == 5'd17))
      psw_q <= m_next_i;
    else if (retire_i && m_write_b_i && (m_write_addr_b_i == 5'd17))
      psw_q <= m_next_b_i;
  end
endmodule

`endif  // BESM6_ARCH_REGS_SV
