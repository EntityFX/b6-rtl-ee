// Five-stage pipeline core (M3.1 EX1/EX2 split), M3a ordinary ISA +
// M3b1 FPU/extracode datapath.
//
// Stage layout:
//
//   IF -> IF/ID -> ID -> ID/EX -> EX1 -> EX1/EX2 -> EX2/MEM-WB -> MEM-WB
//
// EX1 is the combinational execute stage: the 48-bit logic ALU, EA/address
// and M-target arithmetic, the wide branch condition and store-data capture.
// The EX1/EX2 register then feeds the EX2 result select, ID forwarding, the
// taken-branch redirect and MEM-WB.  This keeps the ALU/condition cone out of
// the forwarding, redirect and fetch-FIFO control paths (M3.1).  The cost is
// one extra pipeline register and one extra RAW/load-use bubble.
//
// M3a closes the ordinary-instruction subset described in
// docs/pipeline.md:
//
//   * ID  : besm6_decoder, direct M/EA select, A/Y/R/C/M reads, forwarding;
//   * EX1 : besm6_alu, load issue by effective address, store-data capture,
//           branch condition/target; results latch into EX1/EX2;
//   * EX2 : result select, registered branch redirect and forwarding boundary;
//   * WB  : memory wait/ready, load capture, store commit, the *only*
//           architectural write (fetch_capture_i + retire_i), retired_o++,
//           the STX/XTS/ITS/STI two-step stack sequence, the second M write
//           port, UTC/WTC + ApplyC, and store-to-fetch coherence.
//
// M3b1 adds the FPU group (A+X .. YTA) and the extracode service boundary
// (E50-E77).  The retimed FPU unit keeps add/sub/mul/exp/misc on a one-cycle
// fast path and holds long DIV/PACK/UNPACK/COUNT/ANX operations in MEM-WB
// until the unit reports a completed result.  Extracode
// requests start in EX1, wait for the external req/done boundary, latch into
// EX2, and commit (A/R, M14 = EA, ext_skip_half, vector branch) only in
// MEM-WB.  No service
// result is invented: halt/trap/unsupported stay terminal, and a wrapper that
// never answers leaves the instruction executing forever.
//
// Everything outside this subset is *explicitly* rejected: the instruction is
// tagged unsupported in ID and becomes a terminal trap in MEM-WB, with no
// architectural write and no retire.  Nothing is silently executed as a NOP.
//
// M3b2a adds the real STOP/halt and clear semantics, environment
// completion_held/fault holds, precise MEM-WB fetch/data fault exceptions,
// supervisor entry/return (IJ reg=2/3), native/supervisor vector routing and
// the E75/overflow/div-zero arithmetic intercept.
//
// M3b2b adds the native IRQ entry/return path (level edge -> sticky pending,
// RETIRE-only acceptance, M27/M23 save, ApplyC clear, IJ reg=3 return) and the
// E67 debug-watch owner (arm/one-shot fetch and memory hit, abort without
// retire, cont redirect, dbg_hold_c_active).  IRQ/debug live on the same
// MEM-WB commit priority as the golden core.
//
// This module is still a separate core: it is not listed in
// sv/rtl/besm6_rtl.f and is not wired into any SoC.
`ifndef BESM6_CORE_PIPE_SV
`define BESM6_CORE_PIPE_SV

// Self-contained compile support: the canonical filelist may list these
// modules explicitly, and lint/synthesis commands can compile the core on its
// own.  Every included file has its own include guard, so listing both this
// file and its dependencies is harmless.
`include "common/besm6_pkg.sv"
`include "cpu/besm6_decoder.sv"
`include "cpu/besm6_address_unit.sv"
`include "cpu/besm6_alu.sv"
`include "cpu/besm6_arch_regs.sv"
`include "cpu/besm6_pipe_mem_if.sv"
`include "cpu/besm6_fetch_fifo.sv"
`include "cpu/besm6_pipe_if.sv"
`include "cpu/besm6_pipe_hazard.sv"
`include "services/besm6_extracode.sv"
`include "cpu/besm6_fpu_unit.sv"
`include "soc/besm6_mmu_rp.sv"

module besm6_core_pipe #(
    parameter int FIFO_DEPTH = 4,
    parameter int WORD_W     = 48,
    parameter int ADDR_W     = 15,
    parameter int CNT_W      = $clog2(FIFO_DEPTH + 1),
    parameter int ENTRY_W    = WORD_W + ADDR_W + 2,
    // Real BESM-6 RP/RZ MMU.  Enabled by default with the architectural reset
    // state (supervisor, БлП/БлЗ/БлПр set, RP/RZ zero), which is exactly
    // physical addressing for the kernel and every existing hosted/machine
    // test.  Set 0 only for a deliberate historical build.
    parameter bit MMU_RP_ENABLE = 1'b1
) (
    input  logic                   clk,
    input  logic                   rst,
    input  logic                   boot_load_i,
    input  logic [ADDR_W-1:0]      boot_k_i,
    input  logic                   boot_h_i,

    // Environment control.  clear_i resets pipeline and architectural state
    // (including retired_o); completion_held_i and fault_i hold the MEM-WB
    // commit boundary without flushing the owning instruction, exactly like
    // the golden core's control hold_effect.
    input  logic                   clear_i = 1'b0,
    input  logic                   completion_held_i = 1'b0,
    input  logic                   fault_i = 1'b0,

    // Privileged-state bootstrap/debug load.  The running OS changes RUU only
    // through trap entry and IJ return, and changes PSW through the
    // architectural mode-bit instructions.  These ports are the external
    // SoC-supervisor/debug door used to seed the reset image and to place a
    // test or monitor into user mode; they are not a translation bypass.
    input  logic                   psw_load_we_i = 1'b0,
    input  logic [14:0]            psw_load_i = 15'd0,
    input  logic                   ruu_load_we_i = 1'b0,
    input  logic [8:0]             ruu_load_i = 9'o4,
    // Wired ГРП bits from the native I/O module.  002 037 cannot clear them
    // and 002 0237 always reports them.
    input  logic [47:0]            grp_wired_i = 48'd0,
    // Architectural ABI gate: 32-entry supervisor M[]/PSW-write semantics.
    // 0 keeps the legacy 16-register/C#-ABI harness behaviour bit-exact.
    input  logic                   kernel_abi_i = 1'b0,

    // Arithmetic intercept request from the external wrapper (E75(16)).
    input  logic                   xc_intercept_set_i = 1'b0,
    output logic                   intercept_pending_o,
    output logic                   intercept_taken_o,

    // Pipeline-wide flush/redirect interface.  flush_all_i clears the fetch
    // FIFO and all three stage registers; it does not clear arch_regs (reset
    // does).  redirect_i/ext_skip_half_i are external IF controls.
    input  logic                   flush_all_i,
    input  logic                   redirect_i,
    input  logic [ADDR_W-1:0]      redirect_k_i,
    input  logic                   redirect_h_i,
    input  logic                   ext_skip_half_i,

    // Extracode service boundary (E50-E77).  The CPU only issues the ABI
    // request; all service semantics live in the external wrapper.
    output logic                   ext_req_o,
    output logic [6:0]             ext_opcode_o,
    output logic [14:0]            ext_ea_o,
    output logic [14:0]            ext_m14_o,
    output logic [47:0]            ext_a_o,
    output logic [5:0]             ext_r_o,
    input  logic                   ext_done_i = 1'b0,
    input  logic [47:0]            ext_a_i = 48'd0,
    input  logic                   ext_a_we_i = 1'b0,
    input  logic [5:0]             ext_r_i = 6'd0,
    input  logic                   ext_r_we_i = 1'b0,
    input  logic                   ext_halt_i = 1'b0,
    input  logic                   ext_trap_i = 1'b0,
    input  logic                   ext_vector_i = 1'b0,
    // Native privileged completion for 032/033.  When high, those two
    // decoded commands use the ext req/done service instead of the guest
    // supervisor vector.  Default 0 preserves the historical vector path.
    input  logic                   ext_native_i = 1'b0,
    output logic                   ext_busy_o,
    output logic                   ext_done_o,
    output logic                   ext_vector_valid_o,
    output logic [8:0]             ext_vector_addr_o,
    output logic                   ext_supervisor_o,

    // Fetch memory port.
    output logic                   fetch_req_o,
    output logic [ADDR_W-1:0]      fetch_addr_o,
    // Full 17-bit MMU physical fetch address (the legacy 15-bit port above
    // remains the low half for existing debug/panel users).
    output logic [16:0]            fetch_paddr_o,
    input  logic                   fetch_ready_i,
    input  logic [WORD_W-1:0]      fetch_data_i,
    input  logic                   fetch_fault_i,

    // Data memory port.  data_req_o is an operand request (read or write) and
    // is held until data_ready_i completes the handshake.  data_write_o marks
    // a committed full-word store request.  A zero-address store is dropped
    // without a bus transaction.  The operand store buffer and its
    // store-to-load forwarding live inside this core (M4a).
    output logic                   data_req_o,
    output logic                   data_write_o,
    output logic [ADDR_W-1:0]      data_addr_o,
    // Full 17-bit MMU physical data address.
    output logic [16:0]            data_paddr_o,
    output logic [WORD_W-1:0]      data_wdata_o,
    input  logic                   data_ready_i = 1'b1,
    input  logic [WORD_W-1:0]      data_rdata_i,
    // Store-buffer observability for the future SoC wrapper.
    output logic [49:0]            store_word_o,
    output logic [399:0]           store_buffer_flat_o,
    output logic                   store_forward_hit_o,
    // Data-side MMU/bus fault.  It is attached to the owning instruction and
    // becomes a precise MEM-WB exception: nothing commits, younger stages and
    // the fetch stream are flushed, and pipe_fault_o stays latched until
    // clear_i/flush_all_i.
    input  logic                   data_fault_i = 1'b0,

    // Self-modifying store invalidation (FIFO pass-through).
    input  logic                   invalidate_valid_i,
    input  logic [ADDR_W-1:0]      invalidate_addr_i,

    // Speculative fetch PC and FIFO status.
    output logic [ADDR_W-1:0]      if_pc_k_o,
    output logic                   if_pc_h_o,
    output logic                   if_stalled_o,
    output logic                   fifo_empty_o,
    output logic                   fifo_full_o,
    output logic [CNT_W-1:0]       fifo_count_o,

    // IF/ID stage (instruction in ID).  Field names follow plan section 3.1.
    output logic                   if_id_valid_o,
    output logic [23:0]            if_id_w_o,
    output logic [ADDR_W-1:0]      if_id_k_o,
    output logic                   if_id_h_o,
    output logic [ADDR_W-1:0]      if_id_word_addr_o,
    output logic                   if_id_word_valid_o,
    output logic                   if_id_fetch_fault_o,
    output logic [ADDR_W-1:0]      if_id_pred_next_k_o,
    output logic                   if_id_pred_next_h_o,

    // ID/EX stage (instruction in EX).
    output logic                   id_ex_valid_o,
    output logic [23:0]            id_ex_w_o,
    output logic [ADDR_W-1:0]      id_ex_k_o,
    output logic                   id_ex_h_o,
    output logic                   id_ex_fetch_fault_o,

    // EX/MEM-WB stage (instruction at commit).
    output logic                   ex_wb_valid_o,
    output logic [23:0]            ex_wb_w_o,
    output logic [ADDR_W-1:0]      ex_wb_k_o,
    output logic                   ex_wb_h_o,
    output logic                   ex_wb_fetch_fault_o,

    // EX1/EX2 register valid (M3.1).  It is the result/redirect/forwarding
    // boundary between the EX1 ALU+condition cone and MEM-WB.
    output logic                   ex2_valid_o,

    // Hazard/forward tracing.
    output logic                   hazard_stall_id_o,
    output logic                   hazard_stall_if_o,
    output logic                   hazard_flush_if_id_o,
    output logic                   hazard_flush_id_ex_o,
    output logic                   hazard_flush_ex_wb_o,
    output logic [1:0]             fwd_a_o,
    output logic [1:0]             fwd_y_o,
    output logic [1:0]             fwd_r_o,
    output logic [1:0]             fwd_c_o,
    output logic [1:0]             fwd_m0_o,
    output logic [1:0]             fwd_m1_o,

    // Architectural trace / commit status.
    output logic [63:0]            retired_o,
    output logic                   retire_o,
    output logic [WORD_W-1:0]      a_o,
    output logic [WORD_W-1:0]      y_o,
    output logic [5:0]             r_o,
    output logic [ADDR_W-1:0]      k_o,
    output logic                   h_o,
    output logic [ADDR_W-1:0]      c_o,
    output logic                   c_active_o,
    output logic [224:0]           m_flat_o,
    // Supervisor half M16..M31 (M17=PSW, M23=SPSW, M26=ERET, M27=IRET).
    output logic [239:0]           m_hi_flat_o,
    output logic                   pipe_unsupported_o,
    output logic                   pipe_trap_o,
    output logic                   pipe_fatal_o,
    output logic                   pipe_halted_o,
    output logic                   pipe_fault_o,

    // Real RP/RZ MMU observability.  The core itself performs the trap; these
    // ports expose the architectural save image so an OS handler/SoC monitor
    // can read ERET/SPSW/ГРП and the current PSW/RUU.
    output logic [14:0]            mmu_psw_o,
    output logic [8:0]             mmu_ruu_o,
    output logic                   mmu_supervisor_o,
    output logic [47:0]            mmu_grp_o,
    output logic [5:0]             mmu_ruu_ctrl_o,
    output logic [14:0]            mmu_eret_o,
    output logic                   mmu_eret_valid_o,
    output logic [14:0]            mmu_spsw_o,
    output logic                   mmu_fault_o,
    output logic [1:0]             mmu_fault_kind_o,
    output logic [4:0]             mmu_fault_page_o,

    // Minimal 002 «рег» commit observation for the SoC native-I/O mirror.
    // The core still owns the architectural RP/RZ/MGRP/GRP/RUU state; this
    // only publishes the retire-time write so a SoC can mirror 036/037 into
    // besm6_native_io without changing pipeline behaviour.
    output logic                   reg002_we_o,
    output logic [7:0]             reg002_addr_o,
    output logic [47:0]            reg002_data_o,

    // Guest-vector retire tag.  Pulses on the exact instruction whose
    // extracode vector is being applied, with its K/H.  A SoC can use this to
    // replace the vector branch without pattern-matching opcodes.
    output logic                   ext_vector_commit_o,
    output logic [14:0]            ext_vector_commit_k_o,
    output logic                   ext_vector_commit_h_o,

    // Supervisor ABI observability (C# SupervisorControl).  M27 is only
    // written by IRQ entry (M3b2b); M26 and M23 are exercised here.
    output logic [1:0]             sup_mode_o,
    output logic [14:0]            sup_saved_flags_o,
    output logic [14:0]            sup_m26_o,
    output logic [14:0]            sup_m27_o,
    output logic [14:0]            sup_status_o,
    output logic                   sup_ret_o,

    // Native interrupt entry (C# EnterExternal).  The level is edge-detected
    // into a sticky pending bit and accepted only on a MEM-WB commit.  A
    // blocked cause keeps the pending bit set for the next RETIRE.
    input  logic                   irq_i = 1'b0,
    input  logic [8:0]             irq_vector_i = 9'd0,
    output logic                   irq_ack_o,
    output logic [14:0]            irq_return_k_o,
    output logic                   irq_return_h_o,
    output logic                   irq_supervisor_o,

    // Debug-watch owner (C# ProcessorDebugWatch / E67).  The external wrapper
    // decodes the E67 word and presents one arm request.  Hits abort the
    // watched instruction without a retire and redirect to cont.
    input  logic                   dbg_arm_valid_i = 1'b0,
    input  logic [14:0]            dbg_arm_xfer_i = 15'd0,
    input  logic [1:0]             dbg_arm_mode_i = 2'd0,
    input  logic [14:0]            dbg_arm_watch_i = 15'd0,
    input  logic [14:0]            dbg_arm_cont_i = 15'd0,
    output logic [14:0]            dbg_prev_abort_o,
    output logic                   dbg_fetch_armed_o,
    output logic                   dbg_mem_armed_o,
    output logic [1:0]             dbg_mode_o,
    output logic [14:0]            dbg_watch_addr_o,
    output logic                   dbg_hit_o,
    output logic [14:0]            dbg_hit_cont_o
);
    import besm6_pkg::*;
    import besm6_fpu_pkg::*;

    localparam logic [1:0] FWD_EX   = 2'd1;
    localparam logic [1:0] FWD_WB   = 2'd2;

    `include "cpu/besm6_core_pipe_decl.svh"
    `include "cpu/besm6_core_pipe_fetch.svh"
    `include "cpu/besm6_core_pipe_if_id.svh"
    `include "cpu/besm6_core_pipe_id.svh"
    `include "cpu/besm6_core_pipe_src_req.svh"
    `include "cpu/besm6_core_pipe_hazard.svh"
    `include "cpu/besm6_core_pipe_id_ex.svh"
    `include "cpu/besm6_core_pipe_ex.svh"
    `include "cpu/besm6_core_pipe_ex2.svh"
    `include "cpu/besm6_core_pipe_xc.svh"
    `include "cpu/besm6_core_pipe_ex_wb.svh"
    `include "cpu/besm6_core_pipe_mem_wb.svh"
    `include "cpu/besm6_core_pipe_mmu.svh"
    `include "cpu/besm6_core_pipe_debug.svh"
    `include "cpu/besm6_core_pipe_irq.svh"
    // ---------------------------------------------------------------------
    // Architectural state: the only write point.
    // ---------------------------------------------------------------------
    logic [63:0] retired_q;
    logic        unsupported_seen_q;
    logic        trap_seen_q;

    assign wb_unsupported_hit = ex_wb_valid_q && !ex_wb_supported_q;
    // A fetch-tagged fault or a data-side fault on the committing store/stack
    // transaction is a precise MEM-WB exception.  It owns the flush and never
    // publishes any architectural state.
    assign wb_data_fault = data_fault_i && (ex_wb_store_q || wb_stack_live);
    assign wb_fault_hit = ex_wb_valid_q && ex_wb_supported_q &&
                          (ex_wb_fault_q || wb_data_fault);
    assign fault_flush = wb_fault_hit && !fault_q && !clear_i;
    // completion_held_i/fault_i hold the commit boundary (no flush), exactly
    // like the golden control hold_effect.  A committed STOP or a latched
    // terminal/fault flushes younger work and stops the fetch stream.
    wire wb_commit = ex_wb_valid_q && ex_wb_supported_q &&
                     !fatal_q && !halted_q && !fault_q && !fault_i &&
                     !completion_held_i && !clear_i && !flush_all_i &&
                     !vec_entry_wait_q && !ex_wb_fault_q && !wb_data_fault &&
                     !wb_mmu_fault &&
                     !dbg_abort_commit && !irq_pre_hold && !fpu_pending &&
                     (!ex_wb_store_q || wb_store_done) &&
                     (!ex_wb_stack_q || stk_done_q);
    assign retire = wb_commit;
    wire wb_stop_commit = wb_commit && (ex_wb_opcode_q == OP_STOP);
    wire wb_ext_terminal = wb_commit && ex_wb_extracode_q &&
                           (ex_wb_ext_halt_q || ex_wb_ext_trap_q ||
                            ex_wb_ext_unsup_q);
    assign halt_flush = wb_stop_commit || wb_ext_terminal;
    // ReturnFromInterrupt is selected by supervisor privilege, not by the
    // saved SupervisorMode tag.  SIMH besm6_cpu.c case 0320 accepts IJ in any
    // supervisor RUU state; the OS Dubna manual SPSW restore can leave
    // sup_mode at Mathematical while RUU is still supervisor, and the guest
    // then executes IJ reg=3 expecting M33 to redirect it.
    assign wb_sup_ret = wb_commit && ex_wb_supported_q &&
                        (ex_wb_opcode_q == OP_IJ) && mmu_supervisor &&
                        !ex_wb_extracode_q;
    assign sup_ret_take = wb_sup_ret;
    assign wb_intercept_take = wb_commit && wb_intercept_cond;
    assign wb_dbg_arm_branch = retire && ex_wb_extracode_q &&
                               (ex_wb_opcode_q == OP_S67) && dbg_pending_q;
    assign dbg_hold_c_active = retire && ex_wb_extracode_q &&
                              (ex_wb_opcode_q == OP_S67);
    // IRQ acceptance follows the golden priority: a successfully retiring
    // instruction with no debug/halt/trap/fault/vector/return block.  An
    // arithmetic intercept may fire on the same RETIRE; arch_regs gives it K
    // precedence, exactly like the golden core.
    //
    // The external request is a *level*: SIMH's main loop takes the interrupt
    // only while `GRP & MGRP` is still non-zero at an instruction boundary.
    // `irq_pending_q` is an edge latch so a short controller pulse is not
    // lost, but a cause that the monitor consumed by polling GRP (e.g. the
    // imitation/CHAN3 fast path at 0o1224) must not later inject a spurious
    // 0o501 entry when PSW БлПр is cleared.  Qualifying the accept with the
    // still-asserted level keeps the edge capture and restores the SIMH
    // semantics; a cause that is still present at the boundary is taken.
    assign irq_take = irq_pending_q && retire && !irq_block && irq_i;

    // Native interrupt entry/return state (identical to the golden core).
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            irq_level_q          <= 1'b0;
            irq_pending_q        <= 1'b0;
            irq_ack_q            <= 1'b0;
            irq_active_q         <= 1'b0;
            irq_return_k_q       <= {ADDR_W{1'b0}};
            irq_return_h_q       <= 1'b0;
        end else if (clear_i) begin
            irq_level_q          <= 1'b0;
            irq_pending_q        <= 1'b0;
            irq_ack_q            <= 1'b0;
            irq_active_q         <= 1'b0;
            irq_return_k_q       <= {ADDR_W{1'b0}};
            irq_return_h_q       <= 1'b0;
        end else begin
            // Sticky level capture: only a new 0->1 edge can re-arm a cause.
            irq_level_q <= irq_i;
            if (irq_take) begin
                irq_pending_q        <= 1'b0;
                irq_ack_q            <= 1'b1;
                irq_active_q         <= 1'b1;
                irq_return_k_q       <= irq_next_k;
                irq_return_h_q       <= irq_next_h;
            end
            // A fresh edge on the same accepting cycle re-arms the pending bit
            // for the next RETIRE; it wins over the acknowledgement.
            if (irq_i && !irq_level_q)
                irq_pending_q <= 1'b1;
            if (!irq_take) begin
                irq_ack_q <= 1'b0;
                if (sup_ret_take)
                    irq_active_q <= 1'b0;
            end
        end
    end

    // Debug-watch owner (C# ProcessorDebugWatch / E67).
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            dbg_fetch_armed_q  <= 1'b0;
            dbg_mem_armed_q    <= 1'b0;
            dbg_mem_mode_q     <= 2'd0;
            dbg_fetch_addr_q   <= {ADDR_W{1'b0}};
            dbg_mem_addr_q     <= {ADDR_W{1'b0}};
            dbg_fetch_cont_q   <= {ADDR_W{1'b0}};
            dbg_mem_cont_q     <= {ADDR_W{1'b0}};
            dbg_prev_abort_q   <= {ADDR_W{1'b0}};
            dbg_pending_q      <= 1'b0;
            dbg_pending_addr_q <= {ADDR_W{1'b0}};
        end else if (clear_i) begin
            dbg_fetch_armed_q  <= 1'b0;
            dbg_mem_armed_q    <= 1'b0;
            dbg_mem_mode_q     <= 2'd0;
            dbg_fetch_addr_q   <= {ADDR_W{1'b0}};
            dbg_mem_addr_q     <= {ADDR_W{1'b0}};
            dbg_fetch_cont_q   <= {ADDR_W{1'b0}};
            dbg_mem_cont_q     <= {ADDR_W{1'b0}};
            dbg_prev_abort_q   <= {ADDR_W{1'b0}};
            dbg_pending_q      <= 1'b0;
            dbg_pending_addr_q <= {ADDR_W{1'b0}};
        end else begin
            // E67 arm.  The xfer target falls back to PreviousDebugAbort and
            // then cont, exactly like the golden owner.
            if (dbg_arm_valid_i && !dbg_pending_q) begin
                dbg_pending_q      <= 1'b1;
                dbg_pending_addr_q <= (dbg_arm_xfer_i != {ADDR_W{1'b0}})
                    ? dbg_arm_xfer_i
                    : (dbg_prev_abort_q != {ADDR_W{1'b0}})
                        ? dbg_prev_abort_q : dbg_arm_cont_i;
                if (dbg_arm_mode_i == 2'd0) begin
                    dbg_fetch_armed_q <= 1'b1;
                    dbg_fetch_addr_q  <= dbg_arm_watch_i;
                    dbg_fetch_cont_q  <= dbg_arm_cont_i;
                end else begin
                    // Modes 1/2 (store/load); mode 3 is rejected by the
                    // wrapper and never reaches this owner.
                    dbg_mem_armed_q <= 1'b1;
                    dbg_mem_mode_q  <= dbg_arm_mode_i;
                    dbg_mem_addr_q  <= dbg_arm_watch_i;
                    dbg_mem_cont_q  <= dbg_arm_cont_i;
                end
            end

            // One-shot hit: record the continuation and disarm before the
            // redirected fetch.  A held instruction is not a hit yet.
            if (dbg_abort_commit) begin
                if (dbg_fetch_hit) begin
                    dbg_fetch_armed_q <= 1'b0;
                    dbg_prev_abort_q  <= dbg_fetch_cont_q;
                end
                if (dbg_mem_hit) begin
                    dbg_mem_armed_q <= 1'b0;
                    dbg_prev_abort_q <= dbg_mem_cont_q;
                end
            end

            // The E67 branch to xfer is held until the owning instruction
            // retires, then consumed.
            if (retire && dbg_pending_q)
                dbg_pending_q <= 1'b0;
        end
    end
    // Intercept/IRQ/debug priority: a synchronous arithmetic intercept owns
    // K/ApplyC when it fires (arch_regs applies this priority internally).

    besm6_extracode u_extracode (
        .clk(clk),
        .rst(rst),
        .clear_i(clear_i),
        .start_i(ext_start),
        .retire_i(retire && ex_wb_extracode_q),
        .opcode_i(id_ex_opcode_q),
        .ea_i(id_ex_ea_q),
        .a_i(id_ex_a_q),
        .r_i(id_ex_r_q),
        .k_i(ex_ext_return_k),
        .h_i(ex_ext_return_h),
        .privileged_i(1'b0),
        .vector_mode_i(ext_vector_i),
        .native_completion_i(ext_native_i),
        .ext_done_i(ext_done_i),
        .ext_a_i(ext_a_i),
        .ext_a_we_i(ext_a_we_i),
        .ext_r_i(ext_r_i),
        .ext_r_we_i(ext_r_we_i),
        .ext_halt_i(ext_halt_i),
        .ext_trap_i(ext_trap_i),
        .busy_o(ext_busy),
        .done_o(ext_done),
        .req_o(ext_req_o),
        .opcode_o(ext_opcode_o),
        .ea_o(ext_ea_o),
        .m14_o(ext_m14_o),
        .a_o(ext_a_o),
        .r_o(ext_r_o),
        .return_k_o(unused_ext_return_k),
        .return_h_o(unused_ext_return_h),
        .supervisor_o(ext_supervisor),
        .privileged_o(unused_ext_privileged),
        .vector_valid_o(ext_vector_valid),
        .vector_addr_o(ext_vector_addr),
        .halt_o(ext_halt),
        .trap_o(ext_trap),
        .unsupported_o(ext_unsup),
        .a_result_o(ext_a_result),
        .a_we_o(ext_a_we),
        .r_result_o(ext_r_result),
        .r_we_o(ext_r_we),
        .m14_we_o(ext_m14_we)
    );

    assign retired_o = retired_q;
    assign retire_o  = retire;
    assign pipe_fatal_o       = fatal_q;
    assign pipe_unsupported_o = unsupported_seen_q;
    assign pipe_trap_o        = trap_seen_q || fault_i || fault_q;
    assign pipe_halted_o      = halted_q;
    assign pipe_fault_o       = fault_q;
    assign intercept_pending_o = intercept_pending_q;
    assign intercept_taken_o   = wb_intercept_take;

    // A committed store (normal ATX or a stack write step) invalidates the
    // speculative fetch stream.  If any younger instruction is already in
    // EX/ID or in the FIFO, the whole younger stream is flushed and restarted
    // from the oldest younger half-word.  This is a conservative but exact
    // store-to-fetch policy: younger instructions have not committed, so
    // re-fetching them observes the new memory image.
    wire wb_stack_write_fire = wb_stk_fire && wb_stk_do_write &&
                               !wb_stack_mmu_fault &&
                               (wb_stk_addr != {ADDR_W{1'b0}});
    wire wb_normal_store_fire = wb_store_accept_now &&
                                !dbg_abort_commit && !irq_pre_hold;
    assign store_coh_valid = wb_stack_write_fire || wb_normal_store_fire;

    always_comb begin
        selfmod_redirect    = 1'b0;
        selfmod_flush_id_ex = 1'b0;
        selfmod_k           = {ADDR_W{1'b0}};
        selfmod_h           = 1'b0;
        if (store_coh_valid) begin
            // Restart from the oldest younger instruction.  M3.1 adds EX2 in
            // front of the old EX/ID/FIFO priority chain.
            if (ex2_valid_q) begin
                selfmod_redirect    = 1'b1;
                selfmod_k           = ex2_k_q;
                selfmod_h           = ex2_h_q;
            end else if (id_ex_valid_q) begin
                selfmod_redirect    = 1'b1;
                selfmod_flush_id_ex = 1'b1;
                selfmod_k           = id_ex_k_q;
                selfmod_h           = id_ex_h_q;
            end else if (if_id_valid_q) begin
                selfmod_redirect    = 1'b1;
                selfmod_k           = if_id_k_q;
                selfmod_h           = if_id_h_q;
            end else if (!fifo_empty_o) begin
                selfmod_redirect    = 1'b1;
                selfmod_k           = fifo_word_addr;
                selfmod_h           = fifo_half;
            end
        end
    end

    // Single data port arbitration: a MEM-WB stack step owns it while it runs;
    // otherwise a pending committing store or the EX read owns it.  The
    // request is a valid/ready transaction and is held until data_ready_i.
    //
    // SoC contract (besm6_bus): after a completion the master must drop req
    // for at least one cycle before a new transaction, otherwise the bus's
    // no-reissue latch blocks it.  The pipeline's data port is a combinational
    // mux, so a store retiring while the younger load already owns the port
    // would keep req continuously high with a *different* address (the OS
    // 0o72164 `ATX 72212` -> `XTA 757` sequence), deadlocking the bus.  Force
    // one turnaround cycle after every accepted data transaction.
    logic data_port_gap_q;
    always_ff @(posedge clk or posedge rst) begin
        if (rst)          data_port_gap_q <= 1'b0;
        else if (clear_i) data_port_gap_q <= 1'b0;
        else              data_port_gap_q <= mem_req_pending && mem_ready;
    end
    assign data_req_o   = mem_req_pending && !data_port_gap_q;
    assign data_write_o = mem_write_pending;
    assign data_addr_o  = mmu_data_paddr[ADDR_W-1:0];
    assign data_paddr_o = mmu_data_paddr;
    assign fetch_paddr_o = mmu_fetch_paddr;
    assign data_wdata_o = mem_wdata_sel;

    // Operand store buffer and store-to-load forwarding.  This is the frozen
    // besm6_memory_if contract (8 direct-mapped slots, addr[2:0], zero operand)
    // plus the full-address tag check needed for forwarding.
    besm6_pipe_mem_if u_data_mem (
        .clk(clk),
        .rst(rst),
        .clear_i(clear_i),
        .req_i(mem_req_pending),
        .write_i(mem_write_pending),
        .addr_i(mem_addr_sel),
        .wdata_i(mem_wdata_sel),
        .ext_ready_i(data_ready_i),
        .ext_rdata_i(data_rdata_i),
        .ready_o(mem_ready),
        .rdata_o(mem_rdata),
        .forward_hit_o(store_forward_hit_o),
        .store_word_o(store_word_o),
        .store_buffer_flat_o(store_buffer_flat_o)
    );

    // A latched trap stops architectural commit (see wb_commit) but keeps
    // the fetch/execute machinery running so a debug flush or redirect can
    // still be observed.  It does not create a silent NOP: no register,
    // memory or retired_o update happens after the trap.
    assign ex_mem_hold = (ex_read_wait || ex_port_conflict || fatal_q ||
                          halted_q || fault_q) && !wb_stack_live;
    assign wb_hold     = wb_store_wait || fatal_q || halted_q || fault_q ||
                         completion_held_i || fault_i || vec_entry_wait_q ||
                         irq_pre_hold || fpu_pending || fpu_busy;
    // M3.1: while a multi-step stack or an extracode sits in EX2, freeze EX1
    // and ID exactly as the old EX-stage hold did.  This keeps a younger
    // instruction from entering EX1 during the extra stage and being captured
    // twice.  EX2 itself still drains to MEM-WB unless WB is holding.
    wire ex2_special_hold = (ex2_valid_q && ex2_stack_q) || ex2_ext_hold;
    assign ex_hold     = ex_mem_hold || stack_id_hold || ex_ext_hold ||
                         wb_hold || ex2_special_hold;
    // The extracode/stack EX2 cycle also freezes the fetch stream.
    assign pipe_hold   = ex_hold || wb_hold;

    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            retired_q            <= 64'd0;
            fatal_q              <= 1'b0;
            unsupported_seen_q   <= 1'b0;
            trap_seen_q          <= 1'b0;
            halted_q             <= 1'b0;
            fault_q              <= 1'b0;
            intercept_pending_q  <= 1'b0;
        end else if (clear_i) begin
            retired_q            <= 64'd0;
            fatal_q              <= 1'b0;
            unsupported_seen_q   <= 1'b0;
            trap_seen_q          <= 1'b0;
            halted_q             <= 1'b0;
            fault_q              <= 1'b0;
            intercept_pending_q  <= 1'b0;
        end else if (flush_all_i) begin
            // Debug flush: clear stage valids, keep architectural retired_o.
            fatal_q            <= 1'b0;
            unsupported_seen_q <= 1'b0;
            trap_seen_q        <= 1'b0;
            halted_q           <= 1'b0;
            fault_q            <= 1'b0;
        end else begin
            if (retire) begin
                // 32+32 increment: the high half only changes on the low-half
                // carry, keeping the 64-bit add off the retire path.
                retired_q[31:0] <= retired_q[31:0] + 32'd1;
                if (&retired_q[31:0])
                    retired_q[63:32] <= retired_q[63:32] + 32'd1;
            end
            if (fault_flush)
                fault_q <= 1'b1;
            if (wb_unsupported_hit) begin
                fatal_q            <= 1'b1;
                unsupported_seen_q <= 1'b1;
                trap_seen_q        <= 1'b1;
            end
            if (wb_stop_commit)
                halted_q <= 1'b1;
            if (wb_ext_terminal) begin
                // A terminal extracode boundary retires its own M14/R state,
                // then stops the machine.  Younger instructions never commit.
                fatal_q  <= 1'b1;
                halted_q <= 1'b1;
                if (ex_wb_ext_trap_q)
                    trap_seen_q <= 1'b1;
                if (ex_wb_ext_unsup_q)
                    unsupported_seen_q <= 1'b1;
            end
            // E75(16) loads exactly one pending intercept; a consumed
            // overflow/div-zero clears it (set wins on a same-cycle pulse,
            // matching the golden core).
            if (xc_intercept_set_i)
                intercept_pending_q <= 1'b1;
            else if (wb_intercept_take)
                intercept_pending_q <= 1'b0;
        end
    end

    // Commit-time publication.  Stack forms publish A/R, M15 (and STI's
    // secondary M[EA&15]) from the MEM-WB recomputation; ordinary
    // instructions keep the EX-computed result path.  C installers write C
    // only for a nonzero new value, matching the golden c_write_en gate.
    wire wb_stack_commit = wb_stack_live && stk_done_q;
    assign wb_ext_vector = ex_wb_valid_q && ex_wb_supported_q &&
                           ex_wb_extracode_q && ex_wb_ext_vector_q;
    wire wb_ext_skip = ex_wb_valid_q && ex_wb_supported_q &&
                       ex_wb_extracode_q && ex_wb_ext_skip_q &&
                       !wb_ext_vector;
    wire [WORD_W-1:0] commit_a_next =
        mmu002_grp_read_commit ? (grp_q | grp_wired_i) :
        wb_stack_commit ? wb_stack_a_next :
        ex_wb_extracode_q ? ex_wb_ext_a_q : wb_a_next;
    wire [WORD_W-1:0] commit_y_next =
        mmu002_grp_read_commit ? arch_y :
        wb_stack_commit ? arch_y : wb_y_next;
    wire [5:0] commit_r_next =
        mmu002_grp_read_commit ? ((arch_r & 6'b100011) | 6'b000100) :
        wb_stack_commit ? wb_stack_r_next :
        ex_wb_extracode_q ? wb_ext_r_next : wb_r_next;
    // C# ComputeDivide throws before publishing, so a div-zero intercept
    // suppresses A/Y; overflow keeps the saturated publish-then-throw result.
    wire intercept_suppress_ay = wb_intercept_take && wb_intercept_div_zero;
    wire commit_write_a = mmu002_grp_read_commit ? 1'b1 :
                          wb_stack_commit ? 1'b1 :
                          (ex_wb_write_a_q && !intercept_suppress_ay);
    wire commit_write_y = mmu002_grp_read_commit ? 1'b0 :
                          wb_stack_commit ? 1'b0 :
                          (ex_wb_write_y_q && !intercept_suppress_ay);
    wire commit_write_r = mmu002_grp_read_commit ? 1'b1 :
                          wb_stack_commit ? 1'b1 : ex_wb_write_r_q;
    wire commit_branch_take = wb_ext_vector || wb_dbg_arm_branch ||
                              (ex_wb_branch_take_q && ex_wb_supported_q);
    wire [ADDR_W-1:0] commit_branch_addr = wb_ext_vector
        ? {6'd0, ex_wb_ext_vector_addr_q}
        : wb_dbg_arm_branch ? dbg_pending_addr_q : ex_wb_branch_addr_q;
    wire [ADDR_W-1:0] commit_m_next =
        wb_stack_commit ? wb_stack_m15_next : wb_m_next;
    wire commit_m_en = wb_stack_commit ? 1'b1 : ex_wb_m_write_en_q;
    wire [4:0] commit_m_addr =
        wb_stack_commit ? 5'd15 : ex_wb_m_write_addr_q;
    wire [ADDR_W-1:0] commit_m_b_next =
        wb_stack_commit ? wb_stack_m_b_next : ex_wb_m_write_b_next_q;
    wire [4:0] commit_m_b_addr =
        wb_stack_commit ? wb_stack_m_b_addr : ex_wb_m_write_b_addr_q;
    wire commit_m_b_en =
        wb_stack_commit ? wb_stack_m_b_en : ex_wb_m_write_b_en_q;

    assign wb_c_next = wb_c_value;

    besm6_arch_regs u_regs (
        .clk(clk),
        .rst(rst),
        .clear_i(clear_i),
        .boot_load_i(boot_load_i),
        .boot_k_i(boot_k_i),
        .boot_h_i(boot_h_i),
        .fetch_capture_i(arch_fetch_capture),
        .retire_i(retire),
        .w_i(ex_wb_w_q),
        .ea_field_i(ex_wb_ea_field_q),
        .reg_i(ex_wb_reg_q),
        .a_next_i(commit_a_next),
        .y_next_i(commit_y_next),
        .r_next_i(commit_r_next),
        .c_next_i(wb_c_value),
        .m_next_i(commit_m_next),
        .m_write_addr_i(commit_m_addr),
        .m_write_i(commit_m_en),
        .m_next_b_i(commit_m_b_next),
        .m_write_addr_b_i(commit_m_b_addr),
        .m_write_b_i(commit_m_b_en),
        .psw_we_i(psw_we),
        .psw_next_i(psw_next),
        .psw_reset_i(abi_sup ? 15'h040F : 15'h200F),
        .psw_o(psw_arch),
        .write_a_i(commit_write_a && ex_wb_supported_q),
        .write_y_i(commit_write_y && ex_wb_supported_q),
        .write_r_i(commit_write_r && ex_wb_supported_q),
        .write_c_i(retire && wb_c_write_actual),
        .branch_take_i(commit_branch_take),
        .branch_addr_i(commit_branch_addr),
        .ext_skip_half_i(wb_ext_skip),
        .intercept_take_i(wb_intercept_take),
        .intercept_addr_i(15'd16),
        // M3b2b: debug watch abort without retire and native IRQ entry.
        .dbg_abort_i(dbg_abort_commit),
        .dbg_abort_addr_i(dbg_abort_addr),
        .dbg_hold_c_active_i(dbg_hold_c_active),
        .irq_take_i(irq_take),
        .irq_vector_i(irq_vector_i),
        .sup_ext_entry_i(wb_ext_vector),
        .sup_ret_take_i(sup_ret_take),
        .sup_ret_reg_i(ex_wb_reg_q),
        .fault_entry_i(mmu_trap_entry),
        .fault_vector_i(mmu_trap_vector),
        .fault_return_k_i(trap_next_k_sel),
        .fault_flags_i(arch_fault_flags),
        .sup_mode_o(sup_mode),
        .sup_saved_flags_o(sup_saved_flags),
        .sup_m26_o(sup_m26),
        .sup_m27_o(sup_m27),
        .sup_status_o(sup_status),
        .a_o(a_o),
        .y_o(y_o),
        .r_o(r_o),
        .k_o(k_o),
        .h_o(h_o),
        .c_o(c_o),
        .c_active_o(c_active_o),
        .ea_o(unused_ea),
        .w_o(unused_w),
        .reg_observed_o(unused_reg_observed),
        .m_flat_o(m_flat_o),
        .m_hi_flat_o(arch_m_hi_flat)
    );

    assign arch_a       = a_o;
    assign arch_y       = y_o;
    assign arch_r       = r_o;
    assign arch_c       = c_o;
    assign arch_c_active = c_active_o;
    assign arch_m_flat  = m_flat_o;
    assign m_hi_flat_o  = arch_m_hi_flat;
    assign abi_sup      = kernel_abi_i;

    // Extracode observability.
    assign ext_busy_o          = ext_busy;
    assign ext_done_o          = ext_done;
    assign ext_vector_valid_o  = ext_vector_valid;
    assign ext_vector_addr_o   = ext_vector_addr;
    assign ext_supervisor_o    = ext_supervisor;

    // Supervisor ABI observability.  sup_ret_o is the one-cycle IJ return
    // strobe that restores K/H/ApplyC/mode/flags.
    assign sup_mode_o        = sup_mode;
    assign sup_saved_flags_o = sup_saved_flags;
    assign sup_m26_o         = sup_m26;
    assign sup_m27_o         = sup_m27;
    assign sup_status_o      = sup_status;
    assign sup_ret_o         = sup_ret_take;

    // Native interrupt observability.
    assign irq_ack_o         = irq_ack_q;
    assign irq_return_k_o    = irq_return_k_q;
    assign irq_return_h_o    = irq_return_h_q;
    assign irq_supervisor_o  = irq_active_q;

    // Debug-watch observability (C# ProcessorDebugWatch).
    assign dbg_prev_abort_o  = dbg_prev_abort_q;
    assign dbg_fetch_armed_o = dbg_fetch_armed_q;
    assign dbg_mem_armed_o   = dbg_mem_armed_q;
    assign dbg_mode_o        = dbg_mem_armed_q ? dbg_mem_mode_q : 2'd0;
    assign dbg_watch_addr_o  = dbg_mem_armed_q ? dbg_mem_addr_q
                                               : dbg_fetch_addr_q;
    assign dbg_hit_o         = dbg_abort_commit;
    assign dbg_hit_cont_o    = dbg_abort_addr;

    // Real RP/RZ MMU observability / trap ABI.
    assign mmu_psw_o         = psw_arch;
    assign mmu_ruu_o         = ruu_q;
    assign mmu_supervisor_o  = mmu_supervisor;
    assign mmu_grp_o         = grp_q | grp_wired_i;
    assign mmu_ruu_ctrl_o    = ruu_ctrl_q;
    assign mmu_eret_o        = mmu_eret_q;
    assign mmu_eret_valid_o  = mmu_eret_valid_q;
    assign mmu_spsw_o        = sup_saved_flags;
    assign mmu_fault_o       = mmu_trap_q;
    assign mmu_fault_kind_o  = mmu_fault_kind_q;
    assign mmu_fault_page_o  = mmu_fault_page_q;

    // 002 write commit mirror.  mmu002_q==1 means the core accepted the 002
    // write itself; the address/data are the same values the core's MMU/ГРП
    // path commits on this edge.
    assign reg002_we_o   = retire && (ex_wb_mmu002_q == 2'd1);
    assign reg002_addr_o = ex_wb_ea_q[7:0];
    assign reg002_data_o = ex_wb_a_q;

    // Exact guest-vector retire tag (see wb_ext_vector in this file).
    assign ext_vector_commit_o   = wb_ext_vector;
    assign ext_vector_commit_k_o = ex_wb_k_q;
    assign ext_vector_commit_h_o = ex_wb_h_q;
endmodule

`endif  // BESM6_CORE_PIPE_SV
