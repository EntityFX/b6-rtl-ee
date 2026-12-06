// Four-stage pipeline core, M3a ordinary ISA + M3b1 FPU/extracode datapath.
//
// Stage layout matches docs/pipeline.md section 2:
//
//   IF  -> IF/ID -> ID -> ID/EX -> EX -> EX/MEM-WB -> MEM-WB
//
// M3a closes the ordinary-instruction subset described in
// docs/pipeline.md:
//
//   * ID  : besm6_decoder, besm6_address_unit, A/Y/R/C/M reads, forwarding;
//   * EX  : besm6_alu, load issue by effective address, store-data capture,
//           branch resolve and IF redirect;
//   * WB  : memory wait/ready, load capture, store commit, the *only*
//           architectural write (fetch_capture_i + retire_i), retired_o++,
//           the STX/XTS/ITS/STI two-step stack sequence, the second M write
//           port, UTC/WTC + ApplyC, and store-to-fetch coherence.
//
// M3b1 adds the FPU group (A+X .. YTA) and the extracode service boundary
// (E50-E77).  The retimed FPU unit keeps add/sub/mul/exp/misc on a one-cycle
// fast path and holds long DIV/PACK/UNPACK/COUNT/ANX operations in MEM-WB
// until the unit reports a completed result.  Extracode
// requests start in EX, wait for the external req/done boundary, and commit
// (A/R, M14 = EA, ext_skip_half, vector branch) only in MEM-WB.  No service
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

module besm6_core_pipe #(
    parameter int FIFO_DEPTH = 4,
    parameter int WORD_W     = 48,
    parameter int ADDR_W     = 15,
    parameter int CNT_W      = $clog2(FIFO_DEPTH + 1),
    parameter int ENTRY_W    = WORD_W + ADDR_W + 2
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
    output logic                   ext_busy_o,
    output logic                   ext_done_o,
    output logic                   ext_vector_valid_o,
    output logic [8:0]             ext_vector_addr_o,
    output logic                   ext_supervisor_o,

    // Fetch memory port.
    output logic                   fetch_req_o,
    output logic [ADDR_W-1:0]      fetch_addr_o,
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
    output logic                   pipe_unsupported_o,
    output logic                   pipe_trap_o,
    output logic                   pipe_fatal_o,
    output logic                   pipe_halted_o,
    output logic                   pipe_fault_o,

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

    // ---------------------------------------------------------------------
    // Forward declarations for the ID/EX, EX and MEM-WB stage wires.  The
    // ID forwarding muxes read EX/WB results, so these must be declared
    // before the hazard unit on tools that require declaration-before-use.
    // ---------------------------------------------------------------------
    logic              id_ex_valid_q;
    logic [23:0]       id_ex_w_q;
    logic [ADDR_W-1:0] id_ex_k_q;
    logic              id_ex_h_q;
    logic              id_ex_fault_q;
    logic              id_ex_supported_q;
    logic [OPCODE_W-1:0] id_ex_opcode_q;
    logic [ADDR_W-1:0]   id_ex_ea_field_q;
    logic [3:0]          id_ex_reg_q;
    logic                id_ex_fp_active_q;
    logic [4:0]          id_ex_fp_op_q;
    logic                id_ex_extracode_q;
    logic                id_ex_operand_read_q;
    logic                id_ex_write_memory_q;
    logic                id_ex_write_a_q;
    logic                id_ex_write_y_q;
    logic                id_ex_write_r_q;
    logic                id_ex_write_m_q;
    logic                id_ex_write_c_q;
    logic                id_ex_predec_q;
    logic                id_ex_stack_multi_q;
    logic                id_ex_m_target_from_eff_q;
    logic                id_ex_m_target_from_field_q;
    logic                id_ex_branch_q;
    logic [2:0]          id_ex_branch_source_q;
    logic [2:0]          id_ex_alu_op_q;
    logic [2:0]          id_ex_rmode_q;
    logic [2:0]          id_ex_a_source_q;
    logic [3:0]          id_ex_m_source_q;
    logic [2:0]          id_ex_y_source_q;
    logic [ADDR_W-1:0]   id_ex_ea_q;
    logic [ADDR_W-1:0]   id_ex_c_applied_q;
    logic [ADDR_W-1:0]   id_ex_selected_m_q;
    logic [ADDR_W-1:0]   id_ex_m_reg_q;
    logic [ADDR_W-1:0]   id_ex_m_target_q;
    logic [ADDR_W-1:0]   id_ex_m_ea_q;
    logic [WORD_W-1:0]   id_ex_a_q;
    logic [WORD_W-1:0]   id_ex_y_q;
    logic [5:0]          id_ex_r_q;

    logic [WORD_W-1:0] ex_alu_result;
    logic [WORD_W-1:0] ex_a_next;
    logic [WORD_W-1:0] ex_y_next;
    logic [5:0]        ex_r_next;
    logic [ADDR_W-1:0] ex_m_next;
    logic [3:0]        ex_m_write_addr;
    logic              ex_m_write_en;
    logic [ADDR_W-1:0] ex_m_write_b_next;
    logic [3:0]        ex_m_write_b_addr;
    logic              ex_m_write_b_en;
    logic              ex_write_a;
    logic              ex_write_y;
    logic              ex_write_r;
    logic              ex_is_c_writer;
    logic              ex_is_load;
    logic              ex_need_read;
    logic              ex_read_req;
    logic              ex_read_done_q;
    logic              ex_read_accept;
    logic [WORD_W-1:0] ex_read_data_q;
    logic [WORD_W-1:0] mem_rdata;
    logic              mem_ready;
    logic              ex_is_ext;
    logic              ex_is_fpu;

    // Extracode boundary wires.  besm6_extracode owns the req/done ABI state;
    // the pipeline only starts it in EX, holds EX until it finishes, and
    // commits its result in MEM-WB.
    logic              ext_busy;
    logic              ext_done;
    logic              ext_halt;
    logic              ext_trap;
    logic              ext_unsup;
    logic              ext_a_we;
    logic [WORD_W-1:0] ext_a_result;
    logic              ext_r_we;
    logic [5:0]        ext_r_result;
    logic              ext_m14_we;
    logic              ext_vector_valid;
    logic [8:0]        ext_vector_addr;
    logic              ext_supervisor;
    logic              ex_ext_hold;
    logic              ex_ext_redirect;

    logic              ex_wb_valid_q;
    logic [23:0]       ex_wb_w_q;
    logic [ADDR_W-1:0] ex_wb_k_q;
    logic              ex_wb_h_q;
    logic              ex_wb_fault_q;
    logic              ex_wb_supported_q;
    logic [OPCODE_W-1:0] ex_wb_opcode_q;
    logic [ADDR_W-1:0]   ex_wb_ea_field_q;
    logic [ADDR_W-1:0]   ex_wb_ea_q;
    logic [3:0]          ex_wb_reg_q;
    logic                ex_wb_write_a_q;
    logic                ex_wb_write_y_q;
    logic                ex_wb_write_r_q;
    logic                ex_wb_write_c_q;
    logic                ex_wb_stack_q;

    logic [3:0]          ex_wb_m_write_addr_q;
    logic                ex_wb_m_write_en_q;
    logic [3:0]          ex_wb_m_write_b_addr_q;
    logic [ADDR_W-1:0]   ex_wb_m_write_b_next_q;
    logic                ex_wb_m_write_b_en_q;
    logic                ex_wb_store_q;
    logic [ADDR_W-1:0]   ex_wb_store_addr_q;
    logic [WORD_W-1:0]   ex_wb_store_data_q;
    logic                ex_wb_store_accepted_q;
    logic                ex_wb_branch_take_q;
    logic [ADDR_W-1:0]   ex_wb_branch_addr_q;
    logic                ex_wb_load_q;
    logic [WORD_W-1:0]   ex_wb_operand_q;
    logic [2:0]          ex_wb_a_source_q;
    logic [2:0]          ex_wb_y_source_q;
    logic [2:0]          ex_wb_alu_op_q;
    logic [2:0]          ex_wb_rmode_q;
    logic                ex_wb_fp_active_q;
    logic [4:0]          ex_wb_fp_op_q;
    logic                ex_wb_extracode_q;
    logic [WORD_W-1:0]   ex_wb_ext_a_q;
    logic                ex_wb_ext_r_we_q;
    logic [5:0]          ex_wb_ext_r_q;
    logic                ex_wb_ext_halt_q;
    logic                ex_wb_ext_trap_q;
    logic                ex_wb_ext_unsup_q;
    logic                ex_wb_ext_vector_q;
    logic [8:0]          ex_wb_ext_vector_addr_q;
    logic                ex_wb_ext_skip_q;
    logic [WORD_W-1:0]   ex_wb_a_q;
    logic [WORD_W-1:0]   ex_wb_a_next_q;
    logic [WORD_W-1:0]   ex_wb_y_next_q;
    logic [5:0]          ex_wb_r_next_q;
    logic [ADDR_W-1:0]   ex_wb_m_next_q;

    logic [WORD_W-1:0] wb_alu_result;
    logic [WORD_W-1:0] wb_operand;
    logic [WORD_W-1:0] wb_a_next;
    logic [WORD_W-1:0] wb_y_next;
    logic [5:0]        wb_r_next;
    logic [ADDR_W-1:0] wb_m_next;
    logic [ADDR_W-1:0] wb_c_next;
    logic [ADDR_W-1:0] wb_c_value;
    logic              wb_c_write_actual;
    logic [96:0]       wb_fpu_res;
    logic [5:0]        wb_fpu_r_xform;
    logic [5:0]        wb_fpu_r_in;
    logic [5:0]        wb_ext_r_next;

    // Retimed FPU unit handshake.  The unit owns the long DIV/PACK/UNPACK/
    // COUNT/ANX loops; MEM-WB holds the owning instruction until it reports a
    // completed result.  Fast operations (add/sub/mul/exp/misc) still finish
    // through the one-cycle fast path, but their result is registered so a
    // completion/fault hold cannot lose it.
    logic              fpu_issue_ready;
    logic              fpu_result_valid;
    logic              fpu_busy;
    logic [96:0]       fpu_result;
    wire               wb_fpu_instr;
    wire               fpu_issue;
    wire               fpu_ack;
    wire               fpu_abort;
    wire               fpu_pending;
    wire               wb_fpu_ready;

    // MEM-WB two-step stack sequence (STX/XTS/ITS/STI).
    logic [1:0]        stk_step_q;
    logic              stk_gap_q;
    logic              stk_done_q;
    logic [WORD_W-1:0] stk_operand_q;
    logic              wb_stk_do_write;
    logic              wb_stk_do_read;
    logic              wb_stk_last;
    logic [ADDR_W-1:0] wb_stk_addr;
    logic [WORD_W-1:0] wb_stk_wdata;
    logic              wb_stk_fire;
    logic              wb_stack_live;
    logic              wb_stack_busy;
    logic              stack_id_hold;

    logic              fatal_q;
    logic              halted_q;
    logic              fault_q;
    // Forward declarations for MEM-WB control referenced by earlier stages.
    wire               retire;
    wire               wb_ext_vector;
    wire               wb_sup_ret;
    wire               halt_flush;
    wire               fault_flush;
    wire               ex_hold;
    wire               wb_hold;
    wire               ex_mem_hold;
    logic              wb_sec_stall;
    wire               stall_if_total;

    // Supervisor/vector classification and the arithmetic intercept.
    logic [1:0]        sup_mode;
    logic [14:0]       sup_saved_flags;
    logic [14:0]       sup_m26;
    logic [14:0]       sup_m27;
    logic [14:0]       sup_status;
    logic              sup_ret_take;
    logic              id_sup_ret_instr;
    logic              ex_sup_ret_instr;
    // The pipeline normally advances architectural K/H on RETIRE, while the
    // golden core advances at PVR.  A vector-entering extracode needs the
    // EnterExtracode save to see the next-sequential K/H image (M26 = K+1 for
    // either half).  Such an instruction spends one extra cycle in MEM-WB:
    // the first edge advances K/H, the RETIRE edge then saves M26 from that
    // next-sequential image and suppresses the ordinary advance.
    logic              vec_entry_wait_q;
    logic              vec_entry_pre_q;
    wire               ex_ext_vector_entering_wb;
    wire               arch_fetch_capture;
    logic              intercept_pending_q;
    logic              wb_intercept_div_zero;
    logic              wb_intercept_overflow;
    logic              wb_intercept_cond;
    logic              wb_intercept_take;

    // Native interrupt state, following the golden core exactly.
    logic              irq_level_q;
    logic              irq_pending_q;
    logic              irq_ack_q;
    logic              irq_active_q;
    logic              irq_return_h_q;
    logic [ADDR_W-1:0] irq_return_k_q;
    logic              irq_block;
    logic              irq_take;

    // Debug-watch owner (C# ProcessorDebugWatch).  Arm fields arrive with the
    // E67 completion; one fetch or CPU memory transaction can hit, abort the
    // watched instruction and redirect to cont.
    logic              dbg_fetch_armed_q;
    logic              dbg_mem_armed_q;
    logic [1:0]        dbg_mem_mode_q;
    logic [ADDR_W-1:0] dbg_fetch_addr_q;
    logic [ADDR_W-1:0] dbg_mem_addr_q;
    logic [ADDR_W-1:0] dbg_fetch_cont_q;
    logic [ADDR_W-1:0] dbg_mem_cont_q;
    logic [ADDR_W-1:0] dbg_prev_abort_q;
    logic              dbg_pending_q;
    logic [ADDR_W-1:0] dbg_pending_addr_q;

    logic              dbg_fetch_hit;
    logic              dbg_mem_hit;
    logic              dbg_stack_hit;
    logic              dbg_abort_commit;
    logic [ADDR_W-1:0] dbg_abort_addr;
    logic              wb_dbg_arm_branch;
    logic              dbg_hold_c_active;
    logic              ex_wb_operand_read_q;
    logic              id_ex_dbg_read_kill;

    // IRQ is accepted one cycle after a one-cycle K/H pre-advance so that the
    // besm6_arch_regs save (M27 = k_o, M23[8] = h_o) sees exactly the golden
    // next-sequential image.  The flag stays set while the instruction is held
    // in MEM-WB so a pre-advance is never repeated.
    logic              irq_pre_q;
    logic              irq_pre_hold;
    logic              irq_wants;
    wire [ADDR_W-1:0]  irq_next_k;
    wire               irq_next_h;
    wire               wb_sup_ret_candidate;
    wire               wb_unsupported_hit;
    wire               wb_data_fault;
    wire               wb_fault_hit;

    // Intentionally unobserved decoder/ALU/arch_regs outputs.  The pipeline
    // uses the architectural state ports, but the submodules also expose
    // observability/status pins that the pipeline does not consume.
    /* verilator lint_off UNUSEDSIGNAL */
    logic [3:0]  unused_alu_flags_ex;
    logic [3:0]  unused_alu_flags_wb;
    logic [3:0]  unused_alu_hi_ex;
    logic [3:0]  unused_alu_hi_wb;
    logic [14:0] unused_ea;
    logic [23:0] unused_w;
    logic [3:0]  unused_reg_observed;
    logic [14:0] unused_ext_return_k;
    logic        unused_ext_return_h;
    logic        unused_ext_privileged;
    /* verilator lint_on UNUSEDSIGNAL */

    // ---------------------------------------------------------------------
    // Fetch FIFO and IF stage.
    // ---------------------------------------------------------------------
    logic                   fifo_push;
    logic                   fifo_pop;
    logic                   fifo_flush;
    logic [ENTRY_W-1:0]     fifo_entry;
    logic [ENTRY_W-1:0]     fifo_head;
    logic [WORD_W-1:0]      fifo_word;
    logic [ADDR_W-1:0]      fifo_word_addr;
    logic                   fifo_half;
    logic                   fifo_fault;
    logic                   if_inv_valid;
    logic [ADDR_W-1:0]      if_inv_addr;

    localparam int FIFO_ADDR_LSB = 2;
    localparam int FIFO_WORD_LSB = ADDR_W + 2;

    assign fifo_word      = fifo_head[FIFO_WORD_LSB +: WORD_W];
    assign fifo_word_addr = fifo_head[FIFO_ADDR_LSB +: ADDR_W];
    assign fifo_half      = fifo_head[1];
    assign fifo_fault     = fifo_head[0];

    // Internal branch redirect resolved in EX.
    logic                   ex_branch_take;
    logic [ADDR_W-1:0]      ex_branch_addr;

    // Store-to-fetch coherence.  A committed store (normal or a stack write
    // step) discards every younger in-flight instruction and the speculative
    // fetch stream, then restarts from the oldest younger address.  The
    // over-approximation is intentional: it is exact for self-modifying code
    // and avoids keeping any stale fetched half-word.
    logic                   store_coh_valid;
    logic                   selfmod_redirect;
    logic [ADDR_W-1:0]      selfmod_k;
    logic                   selfmod_h;
    logic                   selfmod_flush_id_ex;

    // An extracode service runs non-speculatively in the golden core: it does
    // not fetch the following instructions until the service has completed.
    // The service may write memory (hello.dub's S70 loads the next code words),
    // so the pipeline must not let anything prefetched during the service reach
    // execution.  Redirect IF to the sequential next half-word (K+1/H=0, which
    // is also the left-half word skip) and flush the fetch stream for the whole
    // time the extracode is held in EX.  Both halves end at K+1/H=0: a left-half
    // extracode consumes its right half, a right-half one advances to the next
    // word.  A guest vector transfer is resolved in MEM-WB and redirects IF at
    // commit.  IJ in a supervisor context likewise redirects IF from its saved
    // M26/M27 image.
    wire wb_ext_vector_redirect = ex_wb_extracode_q && ex_wb_ext_vector_q &&
                                  ex_wb_supported_q;
    wire [ADDR_W-1:0] wb_sup_ret_k = (ex_wb_reg_q[2:0] == 3'd2) ? sup_m26
                                    : (ex_wb_reg_q[2:0] == 3'd3) ? sup_m27
                                    : {ADDR_W{1'b0}};
    wire wb_sup_ret_h = sup_saved_flags[8];
    // E67 arm branch: the pending xfer (or PreviousDebugAbort/cont fallback)
    // is taken at the E67 RETIRE, before the sequential half advance.
    wire wb_dbg_arm_redirect = wb_dbg_arm_branch;
    wire int_redirect      = ex_branch_take || ex_ext_redirect;
    wire irq_redirect      = irq_take;
    // clear_i is a reset-class redirect to K=0/H=0 (the golden clear_i rule).
    // A debug abort owns the redirect over every other cause (C# DebugFire).
    wire if_redirect       = clear_i || redirect_i || selfmod_redirect ||
                             dbg_abort_commit || int_redirect ||
                             irq_redirect ||
                             wb_ext_vector_redirect || wb_dbg_arm_redirect ||
                             wb_sup_ret || wb_intercept_take;
    wire [ADDR_W-1:0] if_redirect_k = clear_i ? {ADDR_W{1'b0}}
                                     : redirect_i ? redirect_k_i
                                     : dbg_abort_commit ? dbg_abort_addr
                                     : wb_intercept_take ? 15'd16
                                     : irq_redirect ? {6'd0, irq_vector_i}
                                     : selfmod_redirect ? selfmod_k
                                     : wb_ext_vector_redirect
                                         ? {6'd0, ex_wb_ext_vector_addr_q}
                                     : wb_dbg_arm_redirect ? dbg_pending_addr_q
                                     : wb_sup_ret ? wb_sup_ret_k
                                     : ex_ext_redirect
                                         ? (id_ex_k_q + {{(ADDR_W-1){1'b0}}, 1'b1})
                                     : ex_branch_addr;
    wire if_redirect_h     = clear_i ? 1'b0
                                     : redirect_i ? redirect_h_i
                                     : dbg_abort_commit ? 1'b0
                                     : wb_intercept_take ? 1'b0
                                     : irq_redirect ? 1'b0
                                     : selfmod_redirect ? selfmod_h
                                     : wb_sup_ret ? wb_sup_ret_h
                                     : 1'b0;

    logic                   pipe_hold;
    wire if_stall = stall_if_total || pipe_hold;

    // The FIFO's flush branch overrides its compaction result, so the pop
    // input to the FIFO does not need to be gated by flush.  Keeping flush
    // out of this input removes the branch-resolution -> flush -> compaction
    // cone from the FIFO critical path; the core-facing `fifo_pop` below is
    // still fully gated for `fifo_full_i`.
    wire fifo_pop_eff = !fifo_empty_o && !if_stall;

    besm6_fetch_fifo #(
        .DEPTH(FIFO_DEPTH),
        .WORD_W(WORD_W),
        .ADDR_W(ADDR_W),
        .CNT_W(CNT_W),
        .ENTRY_W(ENTRY_W)
    ) u_fetch_fifo (
        .clk(clk),
        .rst(rst),
        .flush_i(fifo_flush),
        .push_i(fifo_push),
        .entry_i(fifo_entry),
        .pop_i(fifo_pop_eff),
        .entry_o(fifo_head),
        .invalidate_valid_i(if_inv_valid),
        .invalidate_addr_i(if_inv_addr),
        .full_o(fifo_full_o),
        .empty_o(fifo_empty_o),
        .count_o(fifo_count_o)
    );

    besm6_pipe_if #(
        .WORD_W(WORD_W),
        .ADDR_W(ADDR_W),
        .ENTRY_W(ENTRY_W)
    ) u_if (
        .clk(clk),
        .rst(rst),
        .boot_load_i(boot_load_i),
        .boot_k_i(boot_k_i),
        .boot_h_i(boot_h_i),
        .flush_i(flush_all_i || clear_i || halted_q || fault_q),
        .redirect_i(if_redirect),
        .redirect_k_i(if_redirect_k),
        .redirect_h_i(if_redirect_h),
        .ext_skip_half_i(ext_skip_half_i),
        .fifo_full_i(fifo_full_o && !fifo_pop),
        .fetch_req_o(fetch_req_o),
        .fetch_addr_o(fetch_addr_o),
        .fetch_ready_i(fetch_ready_i),
        .fetch_data_i(fetch_data_i),
        .fetch_fault_i(fetch_fault_i),
        .fifo_push_o(fifo_push),
        .fifo_entry_o(fifo_entry),
        .invalidate_valid_i(invalidate_valid_i),
        .invalidate_addr_i(invalidate_addr_i),
        .fifo_invalidate_valid_o(if_inv_valid),
        .fifo_invalidate_addr_o(if_inv_addr),
        .if_pc_k_o(if_pc_k_o),
        .if_pc_h_o(if_pc_h_o),
        .stalled_o(if_stalled_o)
    );

    // A branch/vector redirect discards every younger FIFO entry and the
    // younger ID instruction.  flush_all_i/clear_i clear the FIFO and all
    // stages; a latched halt or fault also keeps the fetch stream stopped.
    assign fifo_flush = flush_all_i || clear_i || halted_q || fault_q ||
                        hazard_flush_if_id_o;
    assign fifo_pop   = !fifo_empty_o && !fifo_flush && !if_stall;

    // ---------------------------------------------------------------------
    // IF/ID register.  Plan section 3.1 fields.
    // ---------------------------------------------------------------------
    logic              if_id_valid_q;
    logic [23:0]       if_id_w_q;
    logic [ADDR_W-1:0] if_id_k_q;
    logic              if_id_h_q;
    logic              if_id_fault_q;

    assign if_id_valid_o       = if_id_valid_q;
    assign if_id_w_o           = if_id_w_q;
    assign if_id_k_o           = if_id_k_q;
    assign if_id_h_o           = if_id_h_q;
    assign if_id_word_addr_o   = if_id_k_q;
    assign if_id_word_valid_o  = if_id_valid_q;
    assign if_id_fetch_fault_o = if_id_fault_q;
    assign if_id_pred_next_k_o = if_id_h_q ? (if_id_k_q + {{(ADDR_W-1){1'b0}}, 1'b1})
                                           : if_id_k_q;
    assign if_id_pred_next_h_o = ~if_id_h_q;

    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            if_id_valid_q <= 1'b0;
            if_id_w_q     <= 24'd0;
            if_id_k_q     <= {ADDR_W{1'b0}};
            if_id_h_q     <= 1'b0;
            if_id_fault_q <= 1'b0;
        end else if (clear_i) begin
            if_id_valid_q <= 1'b0;
            if_id_w_q     <= 24'd0;
            if_id_k_q     <= {ADDR_W{1'b0}};
            if_id_h_q     <= 1'b0;
            if_id_fault_q <= 1'b0;
        end else if (flush_all_i || hazard_flush_if_id_o) begin
            if_id_valid_q <= 1'b0;
        end else if (if_stall) begin
            // Freeze IF/ID; the same instruction is presented next cycle.
        end else if (!fifo_empty_o) begin
            if_id_valid_q <= 1'b1;
            if_id_w_q     <= fifo_half ? fifo_word[23:0] : fifo_word[47:24];
            if_id_k_q     <= fifo_word_addr;
            if_id_h_q     <= fifo_half;
            if_id_fault_q <= fifo_fault;
        end else begin
            if_id_valid_q <= 1'b0;
        end
    end

    // ---------------------------------------------------------------------
    // ID: decode and operand read.
    // ---------------------------------------------------------------------
    logic [23:0]            id_w;
    logic [OPCODE_W-1:0]    id_opcode;
    logic [ADDR_W-1:0]      id_ea_field;
    logic [3:0]             id_reg;

    assign id_w        = if_id_w_q;
    assign id_opcode   = opcode_of(id_w);
    assign id_ea_field = address_of(id_w);
    assign id_reg      = id_w[23:20];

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

    besm6_decoder u_decoder (
        .opcode_i(id_opcode),
        .privileged_i(1'b0),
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
        .operand_read_o(d_operand_read),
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

    // Architectural registers read port.
    logic [WORD_W-1:0]      arch_a;
    logic [WORD_W-1:0]      arch_y;
    logic [5:0]             arch_r;
    logic [ADDR_W-1:0]      arch_c;
    logic                   arch_c_active;
    logic [224:0]           arch_m_flat;
    logic [ADDR_W-1:0]      m_arch [0:15];

    assign m_arch[0] = {ADDR_W{1'b0}};
    for (genvar mi = 1; mi <= 15; mi++) begin : gen_m_arch
        assign m_arch[mi] = arch_m_flat[(mi-1)*ADDR_W +: ADDR_W];
    end

    // Supported M3b1 opcode sets.  The ordinary set is the M3a datapath; the
    // FPU set is the complete decoder floating group; every decoder extracode
    // (E50-E77 plus the supervisor forms) enters the real service boundary.
    // STOP and native dispatch stay unsupported (M3b2).
    logic id_is_ordinary;
    always_comb begin
        id_is_ordinary = 1'b0;
        unique case (id_opcode)
            OP_AAX, OP_AEX, OP_AOX,
            OP_XTA, OP_ATX, OP_ITA,
            OP_XTR, OP_NTR, OP_UTC, OP_WTC,
            OP_ATI, OP_MTJ, OP_J_PLUS_M, OP_VTM, OP_UTM,
            OP_STX, OP_XTS, OP_ITS, OP_STI,
            OP_UJ, OP_VJM, OP_VZM, OP_V1M, OP_S36, OP_VLM,
            OP_UZA, OP_U1A, OP_STOP:
                id_is_ordinary = 1'b1;
            default:
                id_is_ordinary = 1'b0;
        endcase
    end

    logic id_is_fpu;
    always_comb begin
        id_is_fpu = 1'b0;
        unique case (id_opcode)
            OP_A_PLUS_X, OP_A_MINUS_X, OP_X_MINUS_A, OP_AMX,
            OP_A_MUL_X, OP_A_DIV_X,
            OP_E_PLUS_X, OP_E_MINUS_X, OP_E_PLUS_N, OP_E_MINUS_N,
            OP_AVX, OP_ARX, OP_APX, OP_AUX, OP_ACX, OP_ANX,
            OP_ASX, OP_ASN, OP_RTE, OP_YTA:
                id_is_fpu = 1'b1;
            default:
                id_is_fpu = 1'b0;
        endcase
    end

    logic id_is_ext;
    assign id_is_ext = d_extracode && !id_is_fpu;

    // ReturnFromInterrupt: IJ executed while SupervisorMode != Mathematical is
    // the C# return operation, not a new extracode vector.  It forms no EA and
    // reads no operand; the saved M26/M27/M23 image restores K/H/ApplyC/mode.
    assign id_sup_ret_instr = if_id_valid_q && (id_opcode == OP_IJ) &&
                              (sup_mode != 2'd0);

    // The stack forms rely on the decoder's multi-transfer fields.  Checking
    // them here keeps every one of those decoder outputs live and turns a
    // future decoder change into an explicit unsupported instruction rather
    // than a wrong memory sequence.
    localparam logic [1:0] RA_EFF       = 2'd0;
    localparam logic [1:0] RA_M15_MINUS = 2'd1;
    localparam logic [1:0] RA_STI_LOAD  = 2'd2;

    logic id_stack_fields_ok;
    always_comb begin
        id_stack_fields_ok = 1'b1;
        unique case (id_opcode)
            OP_STX: id_stack_fields_ok = d_mem_first_write && d_mem_read &&
                !d_first_addr_sel && (d_read_addr_sel == RA_M15_MINUS) &&
                d_m15_dec && !d_m15_inc && !d_write_m_extra;
            OP_XTS: id_stack_fields_ok = d_mem_first_write && d_mem_read &&
                d_first_addr_sel && (d_read_addr_sel == RA_EFF) &&
                d_m15_inc && !d_m15_dec && !d_write_m_extra;
            OP_ITS: id_stack_fields_ok = d_mem_first_write && !d_mem_read &&
                d_first_addr_sel && (d_read_addr_sel == RA_EFF) &&
                d_m15_inc && !d_m15_dec && !d_write_m_extra;
            OP_STI: id_stack_fields_ok = !d_mem_first_write && d_mem_read &&
                (d_read_addr_sel == RA_STI_LOAD) && d_write_m_extra &&
                !d_first_addr_sel && !d_m15_dec && !d_m15_inc;
            default: id_stack_fields_ok = 1'b1;
        endcase
    end

    logic id_supported;
    always_comb begin
        // A fetch-fault-tagged instruction is still allowed into the pipeline:
        // it must reach MEM-WB to become a precise exception.  STOP is an
        // ordinary retiring instruction (decoder d_halted), not unsupported.
        id_supported = if_id_valid_q &&
                       id_stack_fields_ok &&
                       d_valid && !d_unsupported && !d_trap &&
                       ((id_opcode != OP_STOP) || d_halted) &&
                       ((id_is_ordinary && !d_privileged &&
                         !d_extracode && !d_fp_active) ||
                        (id_is_fpu && d_fp_active && !d_extracode) ||
                        (id_is_ext && d_extracode));
    end

    // C/ApplyC are commit-time state.  The instruction in ID gets the C value
    // installed by its immediate predecessor and ApplyC exactly when that
    // predecessor writes a nonzero C.  In a contiguous stream the predecessor
    // is in EX, else in MEM-WB; otherwise c_active_o already belongs to ID.
    logic              id_c_active;
    logic [ADDR_W-1:0] id_c_val;
    always_comb begin
        id_c_active = id_ex_valid_q ? id_ex_write_c_q :
                     ex_wb_valid_q ? wb_c_write_actual : arch_c_active;
        id_c_val   = (fwd_c_o == FWD_WB) ? wb_c_next : arch_c;
    end

    // ---------------------------------------------------------------
    // Source-requirement signals for the hazard unit.
    // ---------------------------------------------------------------
    logic        id_use_a;
    logic        id_use_y;
    logic        id_use_r;
    logic        id_use_c;
    logic        id_m0_use;
    logic [3:0]  id_m0_idx;
    logic        id_m1_use;
    logic [3:0]  id_m1_idx;

    assign id_m0_idx = id_reg;
    assign id_m0_use = id_supported && (id_reg != 4'd0);

    // Forwarded M[reg] used by the address unit.
    logic [ADDR_W-1:0] id_m_reg_val;
    always_comb begin
        id_m_reg_val = m_arch[id_m0_idx];
        if (fwd_m0_o == FWD_EX)
            id_m_reg_val = ex_m_next;
        else if (fwd_m0_o == FWD_WB)
            id_m_reg_val = wb_m_next;
    end

    logic [ADDR_W-1:0] id_c_applied;
    assign id_c_applied = id_ea_field +
                          (id_c_active ? id_c_val : {ADDR_W{1'b0}});

    // Stack pre-decrement for C# STACK_LOAD_OPS: C-applied address field 0 and
    // register field 15.  XTS instead forms its second address with M15+1.
    logic id_predec;
    assign id_predec = d_stack_load && (id_c_applied == {ADDR_W{1'b0}}) &&
                       (id_reg == 4'd15);

    // Address unit: M[reg] is bypassed through the hazard mux.  M15 needs its
    // own forwarding because STX/XTS/ITS/STI and stack pre-decrement use it
    // even when the encoded register field is not 15.  XTS reads its memory
    // operand with M15+1; a stack pre-decrement reads with M15-1.
    logic [ADDR_W-1:0] id_m15_base;
    logic [ADDR_W-1:0] id_m15_au;
    always_comb begin
        id_m15_base = m_arch[15];
        if (ex_m_write_en && (ex_m_write_addr == 4'd15))
            id_m15_base = ex_m_next;
        else if (ex_m_write_b_en && (ex_m_write_b_addr == 4'd15))
            id_m15_base = ex_m_write_b_next;
        if (ex_wb_m_write_en_q && (ex_wb_m_write_addr_q == 4'd15) &&
            !ex_wb_stack_q)
            id_m15_base = wb_m_next;
        else if (ex_wb_m_write_b_en_q && (ex_wb_m_write_b_addr_q == 4'd15))
            id_m15_base = ex_wb_m_write_b_next_q;

        if (id_opcode == OP_XTS)
            id_m15_au = id_m15_base + {{(ADDR_W-1){1'b0}}, 1'b1};
        else if (id_predec)
            id_m15_au = id_m15_base - {{(ADDR_W-1){1'b0}}, 1'b1};
        else
            id_m15_au = id_m15_base;
    end

    logic [ADDR_W-1:0] m_addr [0:15];
    always_comb begin
        for (int i = 0; i <= 15; i++) begin
            m_addr[i] = m_arch[i];
        end
        m_addr[15] = id_m15_au;
        if ((id_reg != 4'd0) && (id_reg != 4'd15)) begin
            m_addr[id_reg] = id_m_reg_val;
        end
    end

    logic [ADDR_W-1:0] id_selected_m;
    logic [ADDR_W-1:0] id_ea;

    besm6_address_unit u_address (
        .ea_field_i(id_ea_field),
        .reg_i(id_reg),
        .m1_i(m_addr[1]),   .m2_i(m_addr[2]),   .m3_i(m_addr[3]),
        .m4_i(m_addr[4]),   .m5_i(m_addr[5]),   .m6_i(m_addr[6]),
        .m7_i(m_addr[7]),   .m8_i(m_addr[8]),   .m9_i(m_addr[9]),
        .m10_i(m_addr[10]), .m11_i(m_addr[11]), .m12_i(m_addr[12]),
        .m13_i(m_addr[13]), .m14_i(m_addr[14]), .m15_i(m_addr[15]),
        .c_i(id_c_val),
        .c_active_i(id_c_active),
        .effective_addr_o(id_ea),
        .selected_m_o(id_selected_m)
    );

    // Forwarded non-M sources.
    logic [WORD_W-1:0] id_a;
    logic [WORD_W-1:0] id_y;
    logic [5:0]        id_r;
    always_comb begin
        id_a = arch_a;
        if (fwd_a_o == FWD_EX)      id_a = ex_a_next;
        else if (fwd_a_o == FWD_WB) id_a = wb_a_next;

        id_y = arch_y;
        if (fwd_y_o == FWD_EX)      id_y = ex_y_next;
        else if (fwd_y_o == FWD_WB) id_y = wb_y_next;

        id_r = arch_r;
        if (fwd_r_o == FWD_EX)      id_r = ex_r_next;
        else if (fwd_r_o == FWD_WB) id_r = wb_r_next;
    end

    // Multi-step stack forms recompute all values at commit (MEM-WB) from the
    // architectural state, so they do not consume forwarded M/C in ID.  They
    // still hold the younger ID instruction while in EX/WB.
    logic id_stack_multi;
    assign id_stack_multi = id_supported &&
        ((id_opcode == OP_STX) || (id_opcode == OP_XTS) ||
         (id_opcode == OP_ITS) || (id_opcode == OP_STI));

    // Second dynamic M read (M[EA&15] for ITA, M[target] for J+M).  The index
    // is known only after the address unit has resolved EA, hence the two
    // separate hazard ports m0 (reg_field) and m1 (dynamic index).
    always_comb begin
        id_m1_use = 1'b0;
        id_m1_idx = 4'd0;
        if (id_supported && !id_stack_multi && (d_a_source == AS_M_EA)) begin
            id_m1_use = 1'b1;
            id_m1_idx = id_ea[3:0];
        end else if (id_supported && !id_stack_multi &&
                     (d_m_source == MS_M_TARGET)) begin
            id_m1_use = 1'b1;
            id_m1_idx = id_c_applied[3:0];
        end else if (id_supported && !id_stack_multi &&
                     (d_m_source == MS_M_PLUS_M)) begin
            id_m1_use = 1'b1;
            id_m1_idx = id_c_applied[3:0];
        end
    end

    logic [ADDR_W-1:0] id_m_target_val;
    always_comb begin
        id_m_target_val = m_arch[id_m1_idx];
        if (fwd_m1_o == FWD_EX)
            id_m_target_val = ex_m_next;
        else if (fwd_m1_o == FWD_WB)
            id_m_target_val = wb_m_next;
    end

    always_comb begin
        id_use_a = 1'b0;
        id_use_y = 1'b0;
        id_use_r = 1'b0;
        id_use_c = 1'b0;
        if (id_supported) begin
            id_use_a = (d_a_source == AS_ALU) ||
                       (d_a_source == AS_A_HOLD) ||
                       (d_y_source == YS_A) ||
                       (d_write_memory == 1'b1) ||
                       (d_m_source == MS_A_LOW);
            id_use_y = (d_a_source == AS_Y);
            id_use_r = !id_stack_multi &&
                       (((d_write_r == 1'b1) &&
                         (id_opcode != OP_XTR) && (id_opcode != OP_NTR)) ||
                        (id_opcode == OP_UZA) || (id_opcode == OP_U1A));
            id_use_c = id_c_active;
        end
    end

    // Multi-step stack forms freeze the younger ID instruction while they
    // are in EX.  Their M/A publications and memory sequence are resolved at
    // MEM-WB from architectural state, so no speculative forwarding from EX
    // is allowed to leak into a younger instruction.
    wire ex_stack_multi = id_ex_valid_q && id_ex_supported_q &&
                          id_ex_stack_multi_q;

    // FPU and extracode results are final only in MEM-WB (the FPU needs the
    // captured memory operand, the extracode needs the service response).
    // Marking them load-like makes the hazard unit stall a younger consumer
    // instead of forwarding a speculative EX value.
    assign ex_is_ext = id_ex_valid_q && id_ex_supported_q &&
                       id_ex_extracode_q;
    assign ex_is_fpu = id_ex_valid_q && id_ex_supported_q &&
                       id_ex_fp_active_q;

    // IJ in supervisor mode is a return, not an extracode transfer: it does
    // not start the service controller, publish M14, or consume an operand.
    assign ex_sup_ret_instr = ex_is_ext &&
                              (id_ex_opcode_q == OP_IJ) &&
                              (sup_mode != 2'd0);
    wire ex_ext_active = ex_is_ext && !ex_sup_ret_instr;
    // Speculative data-read fault for this instruction.  Store-side faults are
    // checked at MEM-WB where the write actually commits.
    wire ex_data_fault = ex_need_read && !wb_stack_live &&
                         !id_ex_dbg_read_kill && data_fault_i;

    // ---------------------------------------------------------------------
    // Hazard/forwarding unit.
    // ---------------------------------------------------------------------
    besm6_pipe_hazard u_hazard (
        .id_valid_i(if_id_valid_q),
        .ex_valid_i(id_ex_valid_q),
        .wb_valid_i(ex_wb_valid_q),
        .ex_we_a_i(ex_write_a),
        .ex_we_y_i(ex_write_y),
        .ex_we_r_i(ex_write_r),
        .ex_we_c_i(ex_is_c_writer),
        .ex_we_m_i(ex_m_write_en),
        .ex_m_idx_i(ex_m_write_addr),
        .ex_we_m_b_i(ex_m_write_b_en),
        .ex_m_b_idx_i(ex_m_write_b_addr),
        .ex_is_load_i(ex_is_load),
        .wb_we_a_i(ex_wb_write_a_q),
        .wb_we_y_i(ex_wb_write_y_q),
        .wb_we_r_i(ex_wb_write_r_q),
        .wb_we_c_i(wb_c_write_actual),
        .wb_we_m_i(ex_wb_m_write_en_q),
        .wb_m_idx_i(ex_wb_m_write_addr_q),
        .wb_we_m_b_i(ex_wb_m_write_b_en_q),
        .wb_m_b_idx_i(ex_wb_m_write_b_addr_q),
        .wb_ready_i(wb_fpu_ready),
        .id_use_a_i(id_use_a),
        .id_use_y_i(id_use_y),
        .id_use_r_i(id_use_r),
        .id_use_c_i(id_use_c),
        .id_m0_use_i(id_m0_use),
        .id_m0_idx_i(id_m0_idx),
        .id_m1_use_i(id_m1_use),
        .id_m1_idx_i(id_m1_idx),
        .branch_i(int_redirect || redirect_i || ext_skip_half_i ||
                  selfmod_redirect || wb_ext_vector_redirect ||
                  wb_dbg_arm_redirect || dbg_abort_commit || irq_take ||
                  wb_sup_ret || wb_intercept_take),
        .ext_stall_i(ex_stack_multi),
        .commit_flush_i(flush_all_i || clear_i || halt_flush || fault_flush),
        .fwd_a_o(fwd_a_o),
        .fwd_y_o(fwd_y_o),
        .fwd_r_o(fwd_r_o),
        .fwd_c_o(fwd_c_o),
        .fwd_m0_o(fwd_m0_o),
        .fwd_m1_o(fwd_m1_o),
        .stall_id_o(hazard_stall_id_o),
        .stall_if_o(hazard_stall_if_o),
        .flush_if_id_o(hazard_flush_if_id_o),
        .flush_id_ex_o(hazard_flush_id_ex_o),
        .flush_ex_wb_o(hazard_flush_ex_wb_o)
    );

    // The golden STI publishes two different M values in one RETIRE.  The
    // hazard unit exposes both ports but the ID forwarding mux has a single
    // WB value, so an ID read of the secondary index waits for the commit
    // instead of consuming the primary M15 value.
    always_comb begin
        wb_sec_stall = ex_wb_valid_q && ex_wb_m_write_b_en_q &&
            (((id_m0_use) && (id_m0_idx != 4'd0) &&
              (id_m0_idx == ex_wb_m_write_b_addr_q)) ||
             ((id_m1_use) && (id_m1_idx != 4'd0) &&
              (id_m1_idx == ex_wb_m_write_b_addr_q)));
    end

    assign stall_if_total = hazard_stall_if_o || wb_sec_stall;

    // ---------------------------------------------------------------------
    // ID/EX register.
    // ---------------------------------------------------------------------
    assign id_ex_valid_o       = id_ex_valid_q;
    assign id_ex_w_o           = id_ex_w_q;
    assign id_ex_k_o           = id_ex_k_q;
    assign id_ex_h_o           = id_ex_h_q;
    assign id_ex_fetch_fault_o = id_ex_fault_q;

    // A branch resolved in EX does not clear ID/EX (the branch itself lives
    // there).  An external redirect has no owning instruction in EX, so it
    // does clear it.  Internal branches only clear IF/ID.
    wire ext_redirect_kill = redirect_i || ext_skip_half_i ||
                             wb_ext_vector_redirect || wb_dbg_arm_redirect ||
                             dbg_abort_commit || irq_take ||
                             wb_sup_ret || wb_intercept_take;

    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            id_ex_valid_q        <= 1'b0;
            id_ex_w_q            <= 24'd0;
            id_ex_k_q            <= {ADDR_W{1'b0}};
            id_ex_h_q            <= 1'b0;
            id_ex_fault_q        <= 1'b0;
            id_ex_supported_q    <= 1'b0;
            id_ex_opcode_q       <= {OPCODE_W{1'b0}};
            id_ex_ea_field_q     <= {ADDR_W{1'b0}};
            id_ex_reg_q          <= 4'd0;
            id_ex_fp_active_q    <= 1'b0;
            id_ex_fp_op_q        <= FPU_NONE;
            id_ex_extracode_q    <= 1'b0;
            id_ex_operand_read_q <= 1'b0;
            id_ex_write_memory_q <= 1'b0;
            id_ex_write_a_q      <= 1'b0;
            id_ex_write_y_q      <= 1'b0;
            id_ex_write_r_q      <= 1'b0;
            id_ex_write_m_q      <= 1'b0;
            id_ex_write_c_q      <= 1'b0;
            id_ex_predec_q       <= 1'b0;
            id_ex_stack_multi_q  <= 1'b0;
            id_ex_m_target_from_eff_q   <= 1'b0;
            id_ex_m_target_from_field_q <= 1'b0;
            id_ex_branch_q       <= 1'b0;
            id_ex_branch_source_q<= BS_EFFECTIVE;
            id_ex_alu_op_q       <= ALU_PASS_A;
            id_ex_rmode_q        <= RS_HOLD;
            id_ex_a_source_q     <= AS_ALU;
            id_ex_m_source_q     <= MS_ZERO;
            id_ex_y_source_q     <= YS_HOLD;
            id_ex_ea_q           <= {ADDR_W{1'b0}};
            id_ex_c_applied_q    <= {ADDR_W{1'b0}};
            id_ex_selected_m_q   <= {ADDR_W{1'b0}};
            id_ex_m_reg_q        <= {ADDR_W{1'b0}};
            id_ex_m_target_q     <= {ADDR_W{1'b0}};
            id_ex_m_ea_q         <= {ADDR_W{1'b0}};
            id_ex_a_q            <= {WORD_W{1'b0}};
            id_ex_y_q            <= {WORD_W{1'b0}};
            id_ex_r_q            <= 6'd0;
            ex_read_done_q       <= 1'b0;
            ex_read_data_q       <= {WORD_W{1'b0}};
        end else if (clear_i) begin
            id_ex_valid_q        <= 1'b0;
            id_ex_w_q            <= 24'd0;
            id_ex_k_q            <= {ADDR_W{1'b0}};
            id_ex_h_q            <= 1'b0;
            id_ex_fault_q        <= 1'b0;
            id_ex_supported_q    <= 1'b0;
            id_ex_opcode_q       <= {OPCODE_W{1'b0}};
            id_ex_ea_field_q     <= {ADDR_W{1'b0}};
            id_ex_reg_q          <= 4'd0;
            id_ex_fp_active_q    <= 1'b0;
            id_ex_fp_op_q        <= FPU_NONE;
            id_ex_extracode_q    <= 1'b0;
            id_ex_operand_read_q <= 1'b0;
            id_ex_write_memory_q <= 1'b0;
            id_ex_write_a_q      <= 1'b0;
            id_ex_write_y_q      <= 1'b0;
            id_ex_write_r_q      <= 1'b0;
            id_ex_write_m_q      <= 1'b0;
            id_ex_write_c_q      <= 1'b0;
            id_ex_predec_q       <= 1'b0;
            id_ex_stack_multi_q  <= 1'b0;
            id_ex_m_target_from_eff_q   <= 1'b0;
            id_ex_m_target_from_field_q <= 1'b0;
            id_ex_branch_q       <= 1'b0;
            id_ex_branch_source_q<= BS_EFFECTIVE;
            id_ex_alu_op_q       <= ALU_PASS_A;
            id_ex_rmode_q        <= RS_HOLD;
            id_ex_a_source_q     <= AS_ALU;
            id_ex_m_source_q     <= MS_ZERO;
            id_ex_y_source_q     <= YS_HOLD;
            id_ex_ea_q           <= {ADDR_W{1'b0}};
            id_ex_c_applied_q    <= {ADDR_W{1'b0}};
            id_ex_selected_m_q   <= {ADDR_W{1'b0}};
            id_ex_m_reg_q        <= {ADDR_W{1'b0}};
            id_ex_m_target_q     <= {ADDR_W{1'b0}};
            id_ex_m_ea_q         <= {ADDR_W{1'b0}};
            id_ex_a_q            <= {WORD_W{1'b0}};
            id_ex_y_q            <= {WORD_W{1'b0}};
            id_ex_r_q            <= 6'd0;
            ex_read_done_q       <= 1'b0;
            ex_read_data_q       <= {WORD_W{1'b0}};
        end else if (flush_all_i || hazard_flush_id_ex_o ||
                     selfmod_flush_id_ex) begin
            id_ex_valid_q <= 1'b0;
            ex_read_done_q <= 1'b0;
        end else if (ext_redirect_kill) begin
            id_ex_valid_q <= 1'b0;
            ex_read_done_q <= 1'b0;
        end else if (ex_hold) begin
            // Hold the EX instruction while its data port completes.
            if (ex_read_accept) begin
                ex_read_done_q <= 1'b1;
                ex_read_data_q <= mem_rdata;
            end
        end else if (stall_if_total || hazard_flush_if_id_o) begin
            // Load-use bubble, or the younger ID instruction was killed by a
            // branch resolved in EX.  The branch itself is the current ID/EX
            // value and is still captured by EX/MEM-WB on this same edge.
            id_ex_valid_q <= 1'b0;
            ex_read_done_q <= 1'b0;
        end else begin
            id_ex_valid_q        <= if_id_valid_q;
            id_ex_w_q            <= if_id_w_q;
            id_ex_k_q            <= if_id_k_q;
            id_ex_h_q            <= if_id_h_q;
            id_ex_fault_q        <= if_id_fault_q;
            id_ex_supported_q    <= id_supported;
            id_ex_opcode_q       <= id_opcode;
            id_ex_ea_field_q     <= id_ea_field;
            id_ex_reg_q          <= id_reg;
            id_ex_fp_active_q    <= d_fp_active;
            id_ex_fp_op_q        <= d_fp_op;
            id_ex_extracode_q    <= d_extracode;
            id_ex_operand_read_q <= d_operand_read && !id_sup_ret_instr;
            id_ex_write_memory_q <= d_write_memory;
            id_ex_write_a_q      <= d_write_a;
            id_ex_write_y_q      <= d_write_y;
            id_ex_write_r_q      <= d_write_r;
            id_ex_write_m_q      <= d_write_m;
            id_ex_write_c_q      <= d_write_c;
            id_ex_predec_q       <= id_predec;
            id_ex_stack_multi_q  <= id_stack_multi;
            id_ex_m_target_from_eff_q   <= d_m_target_from_eff;
            id_ex_m_target_from_field_q <= d_m_target_from_field;
            id_ex_branch_q       <= d_branch;
            id_ex_branch_source_q<= d_branch_source;
            id_ex_alu_op_q       <= d_alu_op;
            id_ex_rmode_q        <= d_rmode;
            id_ex_a_source_q     <= d_a_source;
            id_ex_m_source_q     <= d_m_source;
            id_ex_y_source_q     <= d_y_source;
            id_ex_ea_q           <= id_ea;
            id_ex_c_applied_q    <= id_c_applied;
            id_ex_selected_m_q   <= id_selected_m;
            id_ex_m_reg_q        <= id_m_reg_val;
            id_ex_m_target_q     <= id_m_target_val;
            id_ex_m_ea_q         <= id_m_target_val;
            id_ex_a_q            <= id_a;
            id_ex_y_q            <= id_y;
            id_ex_r_q            <= id_r;
            ex_read_done_q       <= 1'b0;
            ex_read_data_q       <= {WORD_W{1'b0}};
        end
    end

    // ---------------------------------------------------------------------
    // EX: ALU, store data, branch resolve, load issue.
    // ---------------------------------------------------------------------
    // The pipeline decoder emits only PASS_A/AND/OR/XOR; ADD/SUB/REVSUB are
    // never produced.  A logic-only ALU removes two 52-bit adders from the
    // pipe; the golden core keeps the shared besm6_alu.
    function automatic logic [ALU_W-1:0] alu_logic_only(
        input logic [ALU_W-1:0] a,
        input logic [ALU_W-1:0] b,
        input logic [2:0]       op
    );
        case (op)
            ALU_PASS_A: alu_logic_only = a;
            ALU_PASS_B: alu_logic_only = b;
            ALU_AND:    alu_logic_only = a & b;
            ALU_OR:     alu_logic_only = a | b;
            ALU_XOR:    alu_logic_only = a ^ b;
            default:    alu_logic_only = '0;
        endcase
    endfunction

    assign {unused_alu_hi_ex, ex_alu_result} =
        alu_logic_only({4'b0000, id_ex_a_q}, {ALU_W{1'b0}}, id_ex_alu_op_q);
    assign unused_alu_flags_ex = 4'd0;

    wire ex_ea_zero = (id_ex_ea_q == {ADDR_W{1'b0}});
    // A real data read is issued only for a nonzero operand address.  A
    // multi-step stack form issues its own transactions from MEM-WB.
    assign ex_need_read = id_ex_valid_q && id_ex_supported_q &&
                          id_ex_operand_read_q && !ex_ea_zero;
    // A debug memory watch suppresses the transaction intent before it can
    // reach memory or start an extracode service.  The instruction is still
    // killed at MEM-WB, where the golden core would have aborted it; reads
    // have no architectural side effect, so suppressing the speculative read
    // is exact.  The E67 instruction that arms the watch is never the target
    // of its own arm.
    assign id_ex_dbg_read_kill = id_ex_valid_q && id_ex_supported_q &&
        !id_ex_stack_multi_q && id_ex_operand_read_q &&
        dbg_mem_armed_q && (dbg_mem_mode_q == 2'd2) &&
        (dbg_mem_addr_q == id_ex_ea_q) &&
        !(id_ex_extracode_q && (id_ex_opcode_q == OP_S67));
    // Stack, FPU and extracode values are final only at commit.
    assign ex_is_load = ex_need_read || ex_stack_multi || ex_is_fpu ||
                        ex_ext_active;
    // An extracode owns the whole word and the service may rewrite memory, so
    // the fetch stream is redirected/flushed for the entire EX hold.  The
    // extracode itself stays in EX; only younger fetch/ID work is discarded.
    assign ex_ext_redirect = ex_ext_active;
    assign ex_read_req = ex_need_read && !wb_stack_live && !id_ex_dbg_read_kill;
    assign ex_is_c_writer = id_ex_valid_q && id_ex_supported_q &&
                            id_ex_write_c_q;

    wire ex_atx_stack = (id_ex_opcode_q == OP_ATX) &&
                        (id_ex_c_applied_q == {ADDR_W{1'b0}}) &&
                        (id_ex_reg_q == 4'd15);

    always_comb begin
        // Results that do not depend on a memory operand.  Load-like
        // instructions get the memory-dependent parts recomputed in MEM-WB.
        ex_a_next = ex_alu_result[WORD_W-1:0];
        unique case (id_ex_a_source_q)
            AS_ALU:     ex_a_next = ex_alu_result[WORD_W-1:0];
            AS_MEMORY:  ex_a_next = {WORD_W{1'b0}};
            AS_INDEX_M: ex_a_next = {{(WORD_W-ADDR_W){1'b0}}, id_ex_selected_m_q};
            AS_Y:       ex_a_next = id_ex_y_q;
            AS_A_HOLD:  ex_a_next = id_ex_a_q;
            AS_R:       ex_a_next = {{(WORD_W-6){1'b0}}, id_ex_r_q};
            AS_M_EA:    ex_a_next = {{(WORD_W-ADDR_W){1'b0}}, id_ex_m_ea_q};
            default:    ex_a_next = ex_alu_result[WORD_W-1:0];
        endcase

        unique case (id_ex_y_source_q)
            YS_ALU:  ex_y_next = ex_alu_result[WORD_W-1:0];
            YS_A:    ex_y_next = id_ex_a_q;
            YS_ZERO: ex_y_next = {WORD_W{1'b0}};
            default: ex_y_next = id_ex_y_q;
        endcase

        if (id_ex_opcode_q == OP_XTR) begin
            // A real XTR with a nonzero EA is load-like; the operand is 0 for
            // the zero-operand form, which is the only one resolved here.
            ex_r_next = 6'd0;
        end else if (id_ex_opcode_q == OP_NTR) begin
            ex_r_next = id_ex_c_applied_q[5:0];
        end else begin
            unique case (id_ex_rmode_q)
                RS_LOG:  ex_r_next = (id_ex_r_q & 6'b100011) | 6'b000100;
                RS_ADD:  ex_r_next = (id_ex_r_q & 6'b100011) | 6'b010000;
                RS_MULT: ex_r_next = (id_ex_r_q & 6'b100011) | 6'b001000;
                default: ex_r_next = id_ex_r_q;
            endcase
        end

        unique case (id_ex_m_source_q)
            MS_ZERO:     ex_m_next = {ADDR_W{1'b0}};
            MS_FIELD:    ex_m_next = id_ex_c_applied_q;
            MS_EFF:      ex_m_next = id_ex_ea_q;
            MS_A_LOW:    ex_m_next = id_ex_a_q[ADDR_W-1:0];
            MS_INDEX_M:  ex_m_next = id_ex_selected_m_q;
            MS_M_REG:    ex_m_next = id_ex_m_reg_q;
            MS_M_TARGET: ex_m_next = id_ex_m_target_q;
            MS_M_PLUS_M: ex_m_next = id_ex_m_target_q + id_ex_m_reg_q;
            MS_PC:       ex_m_next = id_ex_k_q + {{(ADDR_W-1){1'b0}}, 1'b1};
            MS_M_PLUS_1: ex_m_next = id_ex_selected_m_q + {{(ADDR_W-1){1'b0}}, 1'b1};
            default:     ex_m_next = {ADDR_W{1'b0}};
        endcase

        if (id_ex_m_target_from_eff_q)
            ex_m_write_addr = id_ex_ea_q[3:0];
        else if (id_ex_m_target_from_field_q)
            ex_m_write_addr = id_ex_c_applied_q[3:0];
        else
            ex_m_write_addr = id_ex_reg_q;

        // Stack forms always publish M15 through the primary port.  STI adds
        // a second M[EA&15] write unless the target is M15 itself.
        if (id_ex_stack_multi_q || id_ex_predec_q)
            ex_m_write_addr = 4'd15;

        ex_m_write_b_en   = id_ex_valid_q && id_ex_supported_q &&
                            (id_ex_opcode_q == OP_STI) &&
                            (id_ex_ea_q[3:0] != 4'd15);
        ex_m_write_b_addr = id_ex_ea_q[3:0];
        ex_m_write_b_next = id_ex_a_q[ADDR_W-1:0];

        // Stack pre-decrement publishes M15-1, which is exactly its effective
        // address (the encoded field is zero and ApplyC is zero).
        if (id_ex_predec_q)
            ex_m_next = id_ex_ea_q;

        // An extracode may publish A and R through the external service, so
        // the hazard unit must treat both as pending while it is in EX.  The
        // real write enables are resolved at commit from the service response.
        ex_write_a = (id_ex_write_a_q && id_ex_valid_q) || ex_ext_active;
        ex_write_y = id_ex_write_y_q && id_ex_valid_q;
        ex_write_r = (id_ex_write_r_q && id_ex_valid_q) || ex_ext_active;

        // Branch condition uses the forwarded A/R and the forwarded M[reg].
        ex_branch_take = 1'b0;
        if (id_ex_valid_q && id_ex_branch_q && id_ex_supported_q) begin
            unique case (id_ex_opcode_q)
                OP_UJ, OP_VJM: ex_branch_take = 1'b1;
                OP_VZM, OP_S36: ex_branch_take =
                    (id_ex_selected_m_q == {ADDR_W{1'b0}});
                OP_V1M, OP_VLM: ex_branch_take =
                    (id_ex_selected_m_q != {ADDR_W{1'b0}});
                OP_UZA: begin
                    if (id_ex_r_q[4])      ex_branch_take = ~id_ex_a_q[40];
                    else if (id_ex_r_q[3]) ex_branch_take = id_ex_a_q[47];
                    else if (id_ex_r_q[2]) ex_branch_take =
                        (id_ex_a_q == {WORD_W{1'b0}});
                    else                   ex_branch_take = 1'b0;
                end
                OP_U1A: begin
                    if (id_ex_r_q[4])      ex_branch_take = id_ex_a_q[40];
                    else if (id_ex_r_q[3]) ex_branch_take = ~id_ex_a_q[47];
                    else if (id_ex_r_q[2]) ex_branch_take =
                        (id_ex_a_q != {WORD_W{1'b0}});
                    else                   ex_branch_take = 1'b0;
                end
                default: ex_branch_take = 1'b0;
            endcase
        end

        unique case (id_ex_branch_source_q)
            BS_EFFECTIVE: ex_branch_addr = id_ex_ea_q;
            BS_FIELD:     ex_branch_addr = id_ex_c_applied_q;
            default:      ex_branch_addr = id_ex_ea_q;
        endcase

        // Every accepted extracode publishes M14 = EA.  This is the only M
        // write an extracode makes; the value also feeds WB forwarding so a
        // younger instruction reading M14 waits for the commit.
        if (ex_ext_active) begin
            ex_m_write_addr = 4'd14;
            ex_m_next       = id_ex_ea_q;
        end

        // ATX increments M15 only for the architectural stack form; VLM
        // publishes only when its branch condition is true.  This assignment
        // is deliberately after ex_branch_take so it observes the value
        // computed in this evaluation, not the previous one.  Pre-decrement
        // and the multi-step stack forms always publish M15.
        ex_m_write_en = id_ex_valid_q && id_ex_supported_q &&
                        ((id_ex_write_m_q &&
                          ((id_ex_opcode_q != OP_ATX) || ex_atx_stack) &&
                          ((id_ex_opcode_q != OP_VLM) || ex_branch_take)) ||
                         id_ex_predec_q ||
                         id_ex_stack_multi_q ||
                         ex_ext_active);
    end

    // ---------------------------------------------------------------------
    // Extracode boundary controller.  Start in EX, hold EX until the controller
    // reaches EX_DONE, then let the owning instruction enter MEM-WB where the
    // A/R result, M14 and vector/skip transfer are committed.  A previous
    // extracode still sitting in MEM-WB keeps the next one out of the service
    // controller, so two extracodes can never share the ABI latches.
    // ---------------------------------------------------------------------
    wire [ADDR_W-1:0] ex_ext_return_k = id_ex_h_q
        ? (id_ex_k_q + {{(ADDR_W-1){1'b0}}, 1'b1}) : id_ex_k_q;
    wire ex_ext_return_h = ~id_ex_h_q;
    wire ext_start = ex_ext_active && !fatal_q && !id_ex_dbg_read_kill;
    wire ext_boundary_done = ext_done | ext_halt | ext_trap | ext_unsup;
    assign ex_ext_hold = ex_ext_active &&
                         (!ext_boundary_done || ex_wb_extracode_q);
    // The cycle this vector-bound extracode enters MEM-WB is the one where
    // architectural K/H is advanced early for its EnterExtracode save.
    assign ex_ext_vector_entering_wb = ex_ext_active &&
                                       ext_boundary_done && ext_vector_valid &&
                                       !ex_wb_extracode_q && !clear_i;

    // ---------------------------------------------------------------------
    // EX/MEM-WB register.
    // ---------------------------------------------------------------------
    assign ex_wb_valid_o       = ex_wb_valid_q;
    assign ex_wb_w_o           = ex_wb_w_q;
    assign ex_wb_k_o           = ex_wb_k_q;
    assign ex_wb_h_o           = ex_wb_h_q;
    assign ex_wb_fetch_fault_o = ex_wb_fault_q;

    // MEM-WB cannot commit while its store transaction is still pending.  The
    // data port is held/valid until the external handshake completes; a store
    // accepted earlier stays latched in ex_wb_store_accepted_q so a later
    // completion/fault hold cannot repeat it.
    wire wb_store          = ex_wb_valid_q && ex_wb_supported_q &&
                             ex_wb_store_q;
    wire wb_store_nonzero  = (ex_wb_store_addr_q != {ADDR_W{1'b0}});
    wire wb_stack_step     = wb_stack_busy && !stk_gap_q;
    wire wb_stack_txn      = wb_stk_do_write || wb_stk_do_read;
    wire wb_stack_zero     = (wb_stk_addr == {ADDR_W{1'b0}});
    // A store/load with a live transaction owns the single data port.  A
    // zero-address stack step uses no transaction and can complete directly.
    wire port_enable       = !clear_i && !halted_q && !fault_q && !fatal_q &&
                             !dbg_abort_commit;
    wire port_stack        = port_enable && wb_stack_step;
    wire port_store        = port_enable && !port_stack && wb_store &&
                             wb_store_nonzero && !ex_wb_store_accepted_q;
    wire port_read         = port_enable && !port_stack && !port_store &&
                             ex_read_req && !ex_read_done_q;
    wire mem_req_pending   = (port_stack && wb_stack_txn && !wb_stack_zero) ||
                             port_store || port_read;
    wire mem_write_pending = port_stack ? (wb_stk_do_write && !wb_stack_zero)
                                        : port_store;
    wire [ADDR_W-1:0] mem_addr_sel = port_stack ? wb_stk_addr
                                   : port_store ? ex_wb_store_addr_q
                                   : id_ex_ea_q;
    wire [WORD_W-1:0] mem_wdata_sel = port_stack ? wb_stk_wdata
                                    : ex_wb_store_data_q;
    wire read_accept       = mem_ready && !mem_write_pending;
    wire write_accept      = mem_ready && mem_write_pending;
    wire wb_stack_txn_done = !wb_stack_txn || wb_stack_zero ||
                             (port_stack &&
                              (wb_stk_do_write ? write_accept : read_accept));
    wire wb_store_accept_now = wb_store && wb_store_nonzero && port_store &&
                               write_accept;
    wire wb_store_done     = wb_store && (!wb_store_nonzero ||
                             ex_wb_store_accepted_q || wb_store_accept_now);
    wire wb_store_wait     = wb_store && !wb_store_done;
    assign ex_read_accept  = port_read && read_accept;
    wire ex_read_wait      = ex_read_req &&
                             !(ex_read_done_q || ex_read_accept);
    // Kept as an explicit comment/hook: a nonzero MEM-WB store owns the port
    // over a younger EX read, so the read waits for the next free cycle.
    wire ex_port_conflict  = ex_read_req && wb_store && wb_store_nonzero &&
                             !ex_wb_store_accepted_q;

    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            ex_wb_valid_q          <= 1'b0;
            ex_wb_w_q              <= 24'd0;
            ex_wb_k_q              <= {ADDR_W{1'b0}};
            ex_wb_h_q              <= 1'b0;
            ex_wb_fault_q          <= 1'b0;
            ex_wb_supported_q      <= 1'b0;
            ex_wb_opcode_q         <= {OPCODE_W{1'b0}};
            ex_wb_ea_field_q       <= {ADDR_W{1'b0}};
            ex_wb_ea_q             <= {ADDR_W{1'b0}};
            ex_wb_reg_q            <= 4'd0;
            ex_wb_rmode_q          <= RS_HOLD;
            ex_wb_fp_active_q      <= 1'b0;
            ex_wb_fp_op_q          <= FPU_NONE;
            ex_wb_extracode_q      <= 1'b0;
            ex_wb_ext_a_q          <= {WORD_W{1'b0}};
            ex_wb_ext_r_we_q       <= 1'b0;
            ex_wb_ext_r_q          <= 6'd0;
            ex_wb_ext_halt_q       <= 1'b0;
            ex_wb_ext_trap_q       <= 1'b0;
            ex_wb_ext_unsup_q      <= 1'b0;
            ex_wb_ext_vector_q     <= 1'b0;
            ex_wb_ext_vector_addr_q<= 9'd0;
            ex_wb_ext_skip_q       <= 1'b0;
            ex_wb_write_a_q        <= 1'b0;
            ex_wb_write_y_q        <= 1'b0;
            ex_wb_write_r_q        <= 1'b0;
            ex_wb_write_c_q        <= 1'b0;
            ex_wb_stack_q          <= 1'b0;
            ex_wb_operand_read_q   <= 1'b0;
            ex_wb_m_write_addr_q   <= 4'd0;
            ex_wb_m_write_en_q     <= 1'b0;
            ex_wb_m_write_b_addr_q <= 4'd0;
            ex_wb_m_write_b_next_q <= {ADDR_W{1'b0}};
            ex_wb_m_write_b_en_q   <= 1'b0;
            ex_wb_store_q          <= 1'b0;
            ex_wb_store_addr_q     <= {ADDR_W{1'b0}};
            ex_wb_store_data_q     <= {WORD_W{1'b0}};
            ex_wb_store_accepted_q <= 1'b0;
            ex_wb_branch_take_q    <= 1'b0;
            ex_wb_branch_addr_q    <= {ADDR_W{1'b0}};
            ex_wb_load_q           <= 1'b0;
            ex_wb_operand_q        <= {WORD_W{1'b0}};
            ex_wb_a_source_q       <= AS_ALU;
            ex_wb_y_source_q       <= YS_HOLD;
            ex_wb_alu_op_q         <= ALU_PASS_A;
            ex_wb_a_q              <= {WORD_W{1'b0}};
            ex_wb_a_next_q         <= {WORD_W{1'b0}};
            ex_wb_y_next_q         <= {WORD_W{1'b0}};
            ex_wb_r_next_q         <= 6'd0;
            ex_wb_m_next_q         <= {ADDR_W{1'b0}};
            stk_step_q             <= 2'd0;
            stk_gap_q              <= 1'b0;
            stk_done_q             <= 1'b0;
            stk_operand_q          <= {WORD_W{1'b0}};
        end else if (clear_i) begin
            ex_wb_valid_q          <= 1'b0;
            ex_wb_w_q              <= 24'd0;
            ex_wb_k_q              <= {ADDR_W{1'b0}};
            ex_wb_h_q              <= 1'b0;
            ex_wb_fault_q          <= 1'b0;
            ex_wb_supported_q      <= 1'b0;
            ex_wb_opcode_q         <= {OPCODE_W{1'b0}};
            ex_wb_ea_field_q       <= {ADDR_W{1'b0}};
            ex_wb_ea_q             <= {ADDR_W{1'b0}};
            ex_wb_reg_q            <= 4'd0;
            ex_wb_rmode_q          <= RS_HOLD;
            ex_wb_fp_active_q      <= 1'b0;
            ex_wb_fp_op_q          <= FPU_NONE;
            ex_wb_extracode_q      <= 1'b0;
            ex_wb_ext_a_q          <= {WORD_W{1'b0}};
            ex_wb_ext_r_we_q       <= 1'b0;
            ex_wb_ext_r_q          <= 6'd0;
            ex_wb_ext_halt_q       <= 1'b0;
            ex_wb_ext_trap_q       <= 1'b0;
            ex_wb_ext_unsup_q      <= 1'b0;
            ex_wb_ext_vector_q     <= 1'b0;
            ex_wb_ext_vector_addr_q<= 9'd0;
            ex_wb_ext_skip_q       <= 1'b0;
            ex_wb_write_a_q        <= 1'b0;
            ex_wb_write_y_q        <= 1'b0;
            ex_wb_write_r_q        <= 1'b0;
            ex_wb_write_c_q        <= 1'b0;
            ex_wb_stack_q          <= 1'b0;
            ex_wb_operand_read_q   <= 1'b0;
            ex_wb_m_write_addr_q   <= 4'd0;
            ex_wb_m_write_en_q     <= 1'b0;
            ex_wb_m_write_b_addr_q <= 4'd0;
            ex_wb_m_write_b_next_q <= {ADDR_W{1'b0}};
            ex_wb_m_write_b_en_q   <= 1'b0;
            ex_wb_store_q          <= 1'b0;
            ex_wb_store_addr_q     <= {ADDR_W{1'b0}};
            ex_wb_store_data_q     <= {WORD_W{1'b0}};
            ex_wb_store_accepted_q <= 1'b0;
            ex_wb_branch_take_q    <= 1'b0;
            ex_wb_branch_addr_q    <= {ADDR_W{1'b0}};
            ex_wb_load_q           <= 1'b0;
            ex_wb_operand_q        <= {WORD_W{1'b0}};
            ex_wb_a_source_q       <= AS_ALU;
            ex_wb_y_source_q       <= YS_HOLD;
            ex_wb_alu_op_q         <= ALU_PASS_A;
            ex_wb_a_q              <= {WORD_W{1'b0}};
            ex_wb_a_next_q         <= {WORD_W{1'b0}};
            ex_wb_y_next_q         <= {WORD_W{1'b0}};
            ex_wb_r_next_q         <= 6'd0;
            ex_wb_m_next_q         <= {ADDR_W{1'b0}};
            stk_step_q             <= 2'd0;
            stk_gap_q              <= 1'b0;
            stk_done_q             <= 1'b0;
            stk_operand_q          <= {WORD_W{1'b0}};
        end else if (flush_all_i || clear_i || hazard_flush_ex_wb_o ||
                     (retire && (wb_ext_vector || wb_intercept_take)) ||
                     irq_take || wb_sup_ret || dbg_abort_commit ||
                     wb_dbg_arm_redirect) begin
            ex_wb_valid_q <= 1'b0;
            ex_wb_store_accepted_q <= 1'b0;
            stk_step_q    <= 2'd0;
            stk_gap_q     <= 1'b0;
            stk_done_q    <= 1'b0;
        end else if (wb_hold) begin
            // Hold the committing store until memory is ready.  If the store
            // handshake completed in this cycle, remember it so a following
            // completion/fault hold cannot repeat the external write.
            if (wb_store_accept_now)
                ex_wb_store_accepted_q <= 1'b1;
        end else if (wb_stack_busy) begin
            // Hold the stack instruction in MEM-WB and advance its memory
            // micro-sequence.  ID/EX and IF/ID are frozen by stack_id_hold.
            ex_wb_store_accepted_q <= 1'b0;
            if (stk_gap_q) begin
                stk_gap_q <= 1'b0;
            end else if (wb_stk_fire) begin
                if (wb_stk_last) begin
                    stk_done_q <= 1'b1;
                    if (wb_stk_do_read)
                        stk_operand_q <= mem_rdata;
                end else begin
                    stk_step_q <= stk_step_q + 2'd1;
                    stk_gap_q  <= 1'b1;
                end
            end
        end else if (ex_mem_hold || ex_ext_hold) begin
            // EX must wait, so MEM-WB takes a bubble after the current
            // instruction (which still commits on this edge).
            ex_wb_valid_q <= 1'b0;
            ex_wb_store_accepted_q <= 1'b0;
            stk_step_q    <= 2'd0;
            stk_gap_q     <= 1'b0;
            stk_done_q    <= 1'b0;
        end else if (selfmod_flush_id_ex) begin
            // The younger EX instruction was discarded by store-to-fetch
            // coherence; do not let it enter MEM-WB after the committing
            // store.  The committing store itself still retires.
            ex_wb_valid_q <= 1'b0;
            ex_wb_store_accepted_q <= 1'b0;
            stk_step_q    <= 2'd0;
            stk_gap_q     <= 1'b0;
            stk_done_q    <= 1'b0;
        end else begin
            ex_wb_valid_q          <= id_ex_valid_q;
            ex_wb_w_q              <= id_ex_w_q;
            ex_wb_k_q              <= id_ex_k_q;
            ex_wb_h_q              <= id_ex_h_q;
            ex_wb_fault_q          <= id_ex_fault_q || ex_data_fault;
            ex_wb_supported_q      <= id_ex_supported_q;
            ex_wb_opcode_q         <= id_ex_opcode_q;
            ex_wb_ea_field_q       <= id_ex_ea_field_q;
            ex_wb_ea_q             <= id_ex_ea_q;
            ex_wb_reg_q            <= id_ex_reg_q;
            ex_wb_rmode_q          <= id_ex_rmode_q;
            ex_wb_fp_active_q      <= ex_is_fpu;
            ex_wb_fp_op_q          <= id_ex_fp_op_q;
            ex_wb_extracode_q      <= ex_ext_active;
            ex_wb_ext_a_q          <= ext_a_result;
            ex_wb_ext_r_we_q       <= ex_ext_active && ext_r_we;
            ex_wb_ext_r_q          <= ext_r_result;
            ex_wb_ext_halt_q       <= ex_ext_active && ext_halt;
            ex_wb_ext_trap_q       <= ex_ext_active && ext_trap;
            ex_wb_ext_unsup_q      <= ex_ext_active && ext_unsup;
            ex_wb_ext_vector_q     <= ex_ext_active && ext_vector_valid;
            ex_wb_ext_vector_addr_q<= ext_vector_addr;
            ex_wb_ext_skip_q       <= ex_ext_active && !id_ex_h_q;
            ex_wb_write_a_q        <= ex_ext_active ? ext_a_we : ex_write_a;
            ex_wb_write_y_q        <= ex_write_y;
            ex_wb_write_r_q        <= ex_ext_active
                                      ? (id_ex_write_r_q || ext_r_we)
                                      : ex_write_r;
            ex_wb_write_c_q        <= id_ex_write_c_q;
            ex_wb_stack_q          <= id_ex_stack_multi_q;
            ex_wb_operand_read_q   <= id_ex_operand_read_q;
            ex_wb_m_write_addr_q   <= ex_ext_active ? 4'd14 : ex_m_write_addr;
            ex_wb_m_write_en_q     <= ex_ext_active ? ext_m14_we : ex_m_write_en;
            ex_wb_m_write_b_addr_q <= ex_ext_active ? 4'd0 : ex_m_write_b_addr;
            ex_wb_m_write_b_next_q <= ex_ext_active
                                      ? {ADDR_W{1'b0}} : ex_m_write_b_next;
            ex_wb_m_write_b_en_q   <= ex_ext_active ? 1'b0 : ex_m_write_b_en;
            ex_wb_store_q          <= id_ex_write_memory_q;
            ex_wb_store_addr_q     <= id_ex_ea_q;
            ex_wb_store_data_q     <= id_ex_a_q;
            ex_wb_store_accepted_q <= 1'b0;
            ex_wb_branch_take_q    <= ex_branch_take;
            ex_wb_branch_addr_q    <= ex_branch_addr;
            ex_wb_load_q           <= ex_is_load;
            ex_wb_operand_q        <= ex_read_done_q ? ex_read_data_q
                                   : ex_read_req   ? mem_rdata
                                   : {WORD_W{1'b0}};
            ex_wb_a_source_q       <= id_ex_a_source_q;
            ex_wb_y_source_q       <= id_ex_y_source_q;
            ex_wb_alu_op_q         <= id_ex_alu_op_q;
            ex_wb_a_q              <= id_ex_a_q;
            ex_wb_a_next_q         <= ex_a_next;
            ex_wb_y_next_q         <= ex_y_next;
            ex_wb_r_next_q         <= ex_r_next;
            ex_wb_m_next_q         <= ex_ext_active ? id_ex_ea_q : ex_m_next;
            stk_step_q             <= 2'd0;
            stk_gap_q              <= 1'b0;
            stk_done_q             <= 1'b0;
        end
    end

    // One-cycle MEM-WB pre-advance for vector-entering extracodes.
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            vec_entry_wait_q <= 1'b0;
            vec_entry_pre_q  <= 1'b0;
        end else if (clear_i) begin
            vec_entry_wait_q <= 1'b0;
            vec_entry_pre_q  <= 1'b0;
        end else begin
            if (ex_ext_vector_entering_wb)
                vec_entry_wait_q <= 1'b1;
            else if (vec_entry_wait_q)
                vec_entry_wait_q <= 1'b0;

            if (vec_entry_wait_q && wb_ext_vector)
                vec_entry_pre_q <= 1'b1;
            else if (vec_entry_pre_q)
                vec_entry_pre_q <= 1'b0;
        end
    end

    // IRQ K/H pre-advance flag.  Set for one cycle before the IRQ-retiring
    // instruction commits; sticky while that instruction is held in MEM-WB so
    // the advance is never repeated, and cleared when it leaves MEM-WB.
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            irq_pre_q <= 1'b0;
        end else if (clear_i) begin
            irq_pre_q <= 1'b0;
        end else if (!ex_wb_valid_q || retire || dbg_abort_commit ||
                     fault_flush || halt_flush || flush_all_i) begin
            irq_pre_q <= 1'b0;
        end else if (irq_wants && !irq_pre_q) begin
            irq_pre_q <= 1'b1;
        end
    end

    assign arch_fetch_capture = retire ? !(vec_entry_pre_q || irq_pre_q)
                                       : ((vec_entry_wait_q && wb_ext_vector) ||
                                          (irq_wants && !irq_pre_q));

    // ---------------------------------------------------------------------
    // MEM-WB: load-result completion, store commit and single commit point.
    // ---------------------------------------------------------------------
    assign wb_operand = ex_wb_load_q ? ex_wb_operand_q : {WORD_W{1'b0}};

    // MEM-WB floating execution.  At this point the instruction is the oldest
    // in the machine, so arch A/Y/R are exactly the values the golden core
    // passes to fpu_exec at RETIRE.  RTE consumes the incoming mode but still
    // ends with SetLogical; every other FPU op uses the decoder's rmode.
    always_comb begin
        unique case (ex_wb_rmode_q)
            RS_LOG:  wb_fpu_r_xform = (arch_r & 6'b100011) | 6'b000100;
            RS_ADD:  wb_fpu_r_xform = (arch_r & 6'b100011) | 6'b010000;
            RS_MULT: wb_fpu_r_xform = (arch_r & 6'b100011) | 6'b001000;
            default: wb_fpu_r_xform = arch_r;
        endcase
    end
    assign wb_fpu_r_in = (ex_wb_opcode_q == OP_RTE) ? arch_r : wb_fpu_r_xform;

    // Retimed FPU handshake.  The owning instruction is held in MEM-WB until
    // the unit raises result_valid_o; commit (retire) is the single ack.
    assign wb_fpu_instr = ex_wb_valid_q && ex_wb_supported_q &&
                          ex_wb_fp_active_q;
    assign fpu_abort     = clear_i || flush_all_i || dbg_abort_commit ||
                           wb_fault_hit;
    assign fpu_issue     = wb_fpu_instr && fpu_issue_ready &&
                           !ex_wb_fault_q && !wb_data_fault &&
                           !fpu_abort && !fatal_q && !halted_q && !fault_q &&
                           !fault_i && !completion_held_i;
    assign fpu_ack       = retire || dbg_abort_commit || wb_fault_hit;
    assign fpu_pending   = wb_fpu_instr && !fpu_result_valid && !fpu_abort;
    // A younger consumer may forward from MEM-WB only when that result is
    // final.  While a slow FPU operation owns MEM-WB this is low and the
    // hazard unit stalls the consumer instead of using a stale WB value.
    assign wb_fpu_ready  = !wb_fpu_instr || fpu_result_valid;

    besm6_fpu_unit u_fpu (
        .clk(clk),
        .rst(rst),
        .clear_i(fpu_abort),
        .issue_valid_i(fpu_issue),
        .issue_ready_o(fpu_issue_ready),
        .op_i(ex_wb_fp_op_q),
        .acc_i(a_o),
        .val_i(wb_operand),
        .prev_y_i(arch_y),
        .r_i(wb_fpu_r_in),
        .imm_i(ex_wb_ea_q),
        .ack_i(fpu_ack),
        .result_valid_o(fpu_result_valid),
        .busy_o(fpu_busy),
        .result_o(fpu_result)
    );

    assign wb_fpu_res = fpu_result;

    // Arithmetic intercept condition.  Div-zero and overflow are detected on
    // the retiring floating instruction, exactly like the golden core, and
    // only consume one armed E75(16) pending bit.  Overflow uses the completed
    // result only, never the held/stale value while the unit is busy.
    assign wb_intercept_div_zero = ex_wb_valid_q && ex_wb_supported_q &&
        ex_wb_fp_active_q && (ex_wb_fp_op_q == FPU_DIV) &&
        (((wb_operand ^ (wb_operand << 1)) & 48'h0000010000000000) == 48'd0);
    assign wb_intercept_overflow = ex_wb_valid_q && ex_wb_supported_q &&
        ex_wb_fp_active_q && fpu_result_valid && wb_fpu_res[96];
    assign wb_intercept_cond = intercept_pending_q &&
        (wb_intercept_div_zero || wb_intercept_overflow);

    // Extracode R publication: an ordinary E50-E77 closes with SetLogical.
    assign wb_ext_r_next = ex_wb_ext_r_we_q
        ? (((ex_wb_opcode_q >= OP_S50) && (ex_wb_opcode_q <= OP_S77))
            ? ((ex_wb_ext_r_q & 6'b100011) | 6'b000100)
            : ex_wb_ext_r_q)
        : ((arch_r & 6'b100011) | 6'b000100);

    // The WB ALU uses the latched A of the owning instruction, not the
    // architectural A (which is committed on this same edge).
    assign {unused_alu_hi_wb, wb_alu_result} =
        alu_logic_only({4'b0000, ex_wb_a_q}, {4'b0000, wb_operand},
                       ex_wb_alu_op_q);
    assign unused_alu_flags_wb = 4'd0;

    // MEM-WB stack forms recompute addresses and publication values from the
    // architectural state.  By definition MEM-WB is the oldest instruction,
    // so every older instruction has already committed and arch_c/c_active are
    // exactly this instruction's C context.
    wire [ADDR_W-1:0] wb_m15 = m_arch[15];
    wire [ADDR_W-1:0] wb_a_low = a_o[ADDR_W-1:0];
    logic [ADDR_W-1:0] wb_sel_m;
    wire [ADDR_W-1:0] wb_stack_ea;
    wire wb_sti_t15;
    wire [ADDR_W-1:0] wb_sti_load_addr;
    logic [ADDR_W-1:0] wb_stack_m15_next;
    wire [WORD_W-1:0] wb_stack_a_next;
    wire [5:0] wb_stack_r_next;
    wire wb_stack_m_b_en;
    wire [3:0] wb_stack_m_b_addr;
    wire [ADDR_W-1:0] wb_stack_m_b_next;

    always_comb begin
        if (ex_wb_reg_q == 4'd0)
            wb_sel_m = {ADDR_W{1'b0}};
        else if (ex_wb_reg_q == 4'd15)
            wb_sel_m = (ex_wb_opcode_q == OP_XTS)
                ? (wb_m15 + {{(ADDR_W-1){1'b0}}, 1'b1}) : wb_m15;
        else
            wb_sel_m = m_arch[ex_wb_reg_q];
    end

    assign wb_stack_ea = ex_wb_ea_field_q + wb_sel_m +
                         (arch_c_active ? arch_c : {ADDR_W{1'b0}});
    assign wb_sti_t15 = (wb_stack_ea[3:0] == 4'd15);
    assign wb_sti_load_addr = wb_sti_t15
        ? wb_a_low : (wb_m15 - {{(ADDR_W-1){1'b0}}, 1'b1});

    always_comb begin
        unique case (ex_wb_opcode_q)
            OP_STX:         wb_stack_m15_next = wb_m15 -
                                {{(ADDR_W-1){1'b0}}, 1'b1};
            OP_XTS, OP_ITS: wb_stack_m15_next = wb_m15 +
                                {{(ADDR_W-1){1'b0}}, 1'b1};
            OP_STI:         wb_stack_m15_next = wb_sti_t15 ? wb_a_low :
                                (wb_m15 - {{(ADDR_W-1){1'b0}}, 1'b1});
            default:        wb_stack_m15_next = wb_m15;
        endcase
    end

    assign wb_stack_a_next = (ex_wb_opcode_q == OP_ITS)
        ? {{(WORD_W-ADDR_W){1'b0}}, m_arch[wb_stack_ea[3:0]]}
        : stk_operand_q;
    assign wb_stack_r_next = (arch_r & 6'b100011) | 6'b000100;
    assign wb_stack_m_b_en   = (ex_wb_opcode_q == OP_STI) && !wb_sti_t15;
    assign wb_stack_m_b_addr = wb_stack_ea[3:0];
    assign wb_stack_m_b_next = wb_a_low;

    assign wb_stack_live = ex_wb_valid_q && ex_wb_supported_q && ex_wb_stack_q;
    assign wb_stack_busy = wb_stack_live && !stk_done_q;
    assign stack_id_hold = wb_stack_live;

    always_comb begin
        wb_stk_do_write = 1'b0;
        wb_stk_do_read  = 1'b0;
        wb_stk_last     = 1'b1;
        wb_stk_addr     = {ADDR_W{1'b0}};
        wb_stk_wdata    = {WORD_W{1'b0}};
        if (ex_wb_stack_q) begin
            unique case (ex_wb_opcode_q)
                OP_STX: begin
                    if (stk_step_q == 2'd0) begin
                        wb_stk_do_write = 1'b1;
                        wb_stk_addr     = wb_stack_ea;
                        wb_stk_wdata    = a_o;
                    end else begin
                        wb_stk_do_read  = 1'b1;
                        wb_stk_addr     = wb_m15 -
                            {{(ADDR_W-1){1'b0}}, 1'b1};
                    end
                    wb_stk_last = (stk_step_q != 2'd0);
                end
                OP_XTS: begin
                    if (stk_step_q == 2'd0) begin
                        wb_stk_do_write = 1'b1;
                        wb_stk_addr     = wb_m15;
                        wb_stk_wdata    = a_o;
                    end else begin
                        wb_stk_do_read  = 1'b1;
                        wb_stk_addr     = wb_stack_ea;
                    end
                    wb_stk_last = (stk_step_q != 2'd0);
                end
                OP_ITS: begin
                    wb_stk_do_write = 1'b1;
                    wb_stk_addr     = wb_m15;
                    wb_stk_wdata    = a_o;
                    wb_stk_last     = 1'b1;
                end
                OP_STI: begin
                    wb_stk_do_read  = 1'b1;
                    wb_stk_addr     = wb_sti_load_addr;
                    wb_stk_last     = 1'b1;
                end
                default: begin end
            endcase
        end
    end

    assign wb_stk_fire = wb_stack_busy && !stk_gap_q && wb_stack_txn_done &&
                         !dbg_abort_commit && !irq_pre_hold;

    // ---------------------------------------------------------------------
    // Debug watch (C# ProcessorDebugWatch / E67).
    //
    // Golden timing is RPK for a fetch watch and the transaction intent for a
    // memory watch.  The pipeline has no speculative architectural side
    // effects except the operand read itself; the check therefore lives at
    // MEM-WB on the committing instruction.  Reads are suppressed in EX while
    // a matching read watch is armed, so no memory/extracode request escapes
    // from an instruction that would have been aborted at SPOP.
    // ---------------------------------------------------------------------
    // The arming E67 instruction was fetched before its own arm took effect;
    // a watch on the E67 word itself is therefore never a hit (documented
    // excluded corner in docs/pipeline.md).
    wire dbg_self_arm = ex_wb_extracode_q && (ex_wb_opcode_q == OP_S67) &&
                        (dbg_pending_q || dbg_arm_valid_i);
    assign dbg_fetch_hit = dbg_fetch_armed_q && ex_wb_valid_q &&
                           ex_wb_supported_q && !ex_wb_h_q &&
                           (dbg_fetch_addr_q == ex_wb_k_q) && !dbg_self_arm;
    assign dbg_stack_hit = wb_stack_live && !stk_done_q && !stk_gap_q &&
        dbg_mem_armed_q && !dbg_self_arm &&
        ((wb_stk_do_write && (dbg_mem_mode_q == 2'd1) &&
          (dbg_mem_addr_q == wb_stk_addr)) ||
         (wb_stk_do_read && (dbg_mem_mode_q == 2'd2) &&
          (dbg_mem_addr_q == wb_stk_addr)));
    assign dbg_mem_hit = dbg_stack_hit ||
        (dbg_mem_armed_q && ex_wb_valid_q && ex_wb_supported_q &&
         !ex_wb_stack_q && !dbg_self_arm &&
         (((dbg_mem_mode_q == 2'd2) && ex_wb_operand_read_q &&
           (dbg_mem_addr_q == ex_wb_ea_q)) ||
          ((dbg_mem_mode_q == 2'd1) && ex_wb_store_q &&
           (dbg_mem_addr_q == ex_wb_store_addr_q))));
    assign dbg_abort_addr = dbg_fetch_hit ? dbg_fetch_cont_q : dbg_mem_cont_q;
    // Debug abort owns the commit even over a fetch-tagged fault (priority
    // debug > halt/trap/fault), but an environment fault/completion hold
    // freezes the owning instruction first, exactly like the golden phases.
    assign dbg_abort_commit = (dbg_fetch_hit || dbg_mem_hit) &&
                              ex_wb_valid_q && ex_wb_supported_q &&
                              !clear_i && !flush_all_i && !fatal_q &&
                              !halted_q && !fault_q && !fault_i &&
                              !completion_held_i;

    // ---------------------------------------------------------------------
    // Native IRQ entry (C# EnterExternal).
    //
    // The golden core advances K/H at PVR, so at RETIRE its k_o/h_o already
    // describe the *next* half-word and arch_regs saves M27 = k_o and
    // M23[8] = h_o.  The pipeline advances K/H at RETIRE, so an IRQ-retiring
    // instruction first gets one MEM-WB pre-advance cycle; the save then sees
    // the same next-sequential image and the ordinary advance is suppressed.
    // ---------------------------------------------------------------------
    assign irq_next_k = ex_wb_k_q + {{(ADDR_W-1){1'b0}}, ex_wb_h_q};
    assign irq_next_h = ~ex_wb_h_q;
    assign wb_sup_ret_candidate = ex_wb_valid_q && ex_wb_supported_q &&
                                  (ex_wb_opcode_q == OP_IJ) &&
                                  (sup_mode != 2'd0) && !ex_wb_extracode_q;
    // Same block set as the golden core.  A blocked cause keeps irq_pending_q
    // set and is retried at the next RETIRE.
    assign irq_block = dbg_abort_commit || dbg_pending_q || fatal_q ||
                       halted_q || fault_q || fault_i ||
                       wb_unsupported_hit || wb_fault_hit ||
                       wb_sup_ret_candidate ||
                       (ex_wb_opcode_q == OP_STOP) ||
                       (ex_wb_extracode_q &&
                        (ex_wb_ext_vector_q || ex_wb_ext_halt_q ||
                         ex_wb_ext_trap_q || ex_wb_ext_unsup_q));
    assign irq_wants = irq_pending_q && ex_wb_valid_q && ex_wb_supported_q &&
                       !irq_block && !clear_i && !flush_all_i &&
                       !vec_entry_wait_q && !vec_entry_pre_q &&
                       !fpu_pending &&
                       (!ex_wb_store_q || wb_store_done) &&
                       (!ex_wb_stack_q || stk_done_q);
    assign irq_pre_hold = irq_wants && !irq_pre_q;

    assign wb_m_next = wb_stack_live ? wb_stack_m15_next : ex_wb_m_next_q;

    // C installers: UTC stores its effective address, WTC the low 15 bits of
    // its memory operand.  Both leave C untouched when the new value is zero,
    // exactly like the golden c_write_en gate.
    always_comb begin
        wb_c_value = (ex_wb_opcode_q == OP_WTC)
            ? wb_operand[ADDR_W-1:0] : ex_wb_ea_q;
    end
    assign wb_c_write_actual = ex_wb_valid_q && ex_wb_supported_q &&
                               ex_wb_write_c_q &&
                               (wb_c_value != {ADDR_W{1'b0}}) && !fatal_q;

    always_comb begin
        wb_a_next = ex_wb_a_next_q;
        wb_y_next = ex_wb_y_next_q;
        wb_r_next = ex_wb_r_next_q;
        if (ex_wb_load_q) begin
            unique case (ex_wb_a_source_q)
                AS_ALU:     wb_a_next = wb_alu_result[WORD_W-1:0];
                AS_MEMORY:  wb_a_next = wb_operand;
                default:    wb_a_next = ex_wb_a_next_q;
            endcase
            unique case (ex_wb_y_source_q)
                YS_ALU:  wb_y_next = wb_alu_result[WORD_W-1:0];
                default: wb_y_next = ex_wb_y_next_q;
            endcase
            if (ex_wb_opcode_q == OP_XTR)
                wb_r_next = wb_operand[46:41];
        end
        if (ex_wb_stack_q) begin
            wb_a_next = wb_stack_a_next;
            wb_y_next = arch_y;
            wb_r_next = wb_stack_r_next;
        end
        if (ex_wb_fp_active_q) begin
            wb_a_next = wb_fpu_res[47:0];
            wb_y_next = wb_fpu_res[95:48];
            wb_r_next = wb_fpu_r_xform;
        end
        if (ex_wb_extracode_q) begin
            wb_a_next = ex_wb_ext_a_q;
            wb_y_next = arch_y;
            wb_r_next = wb_ext_r_next;
        end
    end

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
                     !dbg_abort_commit && !irq_pre_hold && !fpu_pending &&
                     (!ex_wb_store_q || wb_store_done) &&
                     (!ex_wb_stack_q || stk_done_q);
    assign retire = wb_commit;
    wire wb_stop_commit = wb_commit && (ex_wb_opcode_q == OP_STOP);
    wire wb_ext_terminal = wb_commit && ex_wb_extracode_q &&
                           (ex_wb_ext_halt_q || ex_wb_ext_trap_q ||
                            ex_wb_ext_unsup_q);
    assign halt_flush = wb_stop_commit || wb_ext_terminal;
    assign wb_sup_ret = wb_commit && ex_wb_supported_q &&
                        (ex_wb_opcode_q == OP_IJ) && (sup_mode != 2'd0) &&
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
    assign irq_take = irq_pending_q && retire && !irq_block;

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
            if (id_ex_valid_q) begin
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
    assign data_req_o   = mem_req_pending;
    assign data_write_o = mem_write_pending;
    assign data_addr_o  = mem_addr_sel;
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
    assign ex_hold     = ex_mem_hold || stack_id_hold || ex_ext_hold ||
                         wb_hold;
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
            if (retire)
                retired_q <= retired_q + 64'd1;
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
        wb_stack_commit ? wb_stack_a_next :
        ex_wb_extracode_q ? ex_wb_ext_a_q : wb_a_next;
    wire [WORD_W-1:0] commit_y_next =
        wb_stack_commit ? arch_y : wb_y_next;
    wire [5:0] commit_r_next =
        wb_stack_commit ? wb_stack_r_next :
        ex_wb_extracode_q ? wb_ext_r_next : wb_r_next;
    // C# ComputeDivide throws before publishing, so a div-zero intercept
    // suppresses A/Y; overflow keeps the saturated publish-then-throw result.
    wire intercept_suppress_ay = wb_intercept_take && wb_intercept_div_zero;
    wire commit_write_a = wb_stack_commit ? 1'b1 :
                          (ex_wb_write_a_q && !intercept_suppress_ay);
    wire commit_write_y = wb_stack_commit ? 1'b0 :
                          (ex_wb_write_y_q && !intercept_suppress_ay);
    wire commit_write_r = wb_stack_commit ? 1'b1 : ex_wb_write_r_q;
    wire commit_branch_take = wb_ext_vector || wb_dbg_arm_branch ||
                              (ex_wb_branch_take_q && ex_wb_supported_q);
    wire [ADDR_W-1:0] commit_branch_addr = wb_ext_vector
        ? {6'd0, ex_wb_ext_vector_addr_q}
        : wb_dbg_arm_branch ? dbg_pending_addr_q : ex_wb_branch_addr_q;
    wire [ADDR_W-1:0] commit_m_next =
        wb_stack_commit ? wb_stack_m15_next : wb_m_next;
    wire commit_m_en = wb_stack_commit ? 1'b1 : ex_wb_m_write_en_q;
    wire [3:0] commit_m_addr =
        wb_stack_commit ? 4'd15 : ex_wb_m_write_addr_q;
    wire [ADDR_W-1:0] commit_m_b_next =
        wb_stack_commit ? wb_stack_m_b_next : ex_wb_m_write_b_next_q;
    wire [3:0] commit_m_b_addr =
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
        .m_flat_o(m_flat_o)
    );

    assign arch_a       = a_o;
    assign arch_y       = y_o;
    assign arch_r       = r_o;
    assign arch_c       = c_o;
    assign arch_c_active = c_active_o;
    assign arch_m_flat  = m_flat_o;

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
endmodule

`endif  // BESM6_CORE_PIPE_SV
