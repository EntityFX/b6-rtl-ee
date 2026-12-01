// Four-stage pipeline core, M2 datapath.
//
// Stage layout matches docs/pipeline-plan.md section 2:
//
//   IF  -> IF/ID -> ID -> ID/EX -> EX -> EX/MEM-WB -> MEM-WB
//
// M1 delivered the speculative fetch path (besm6_pipe_if + fetch FIFO) and the
// hazard/forwarding helper.  M2 wires the bounded datapath subset described in
// docs/pipeline-m2.md:
//
//   * ID  : besm6_decoder, besm6_address_unit, A/Y/R/C/M reads, forwarding;
//   * EX  : besm6_alu, load issue by effective address, store-data capture,
//           branch resolve and IF redirect;
//   * WB  : memory wait/ready, load capture, store commit, the *only*
//           architectural write (fetch_capture_i + retire_i) and retired_o++.
//
// Everything outside the M2 subset is *explicitly* rejected: the instruction
// is tagged unsupported in ID and becomes a terminal trap in MEM-WB, with no
// architectural write and no retire.  Nothing is silently executed as a NOP.
// The excluded list is in docs/pipeline-m2.md (extracodes/E50-E77, FPU,
// interrupts, debug, MMU/faults, supervisor/IJ/mod, stack forms, STOP, native
// dispatch, C/ApplyC writers).
//
// This module is still a separate core: it is not listed in
// sv/rtl/besm6_rtl.f and is not wired into any SoC.
`ifndef BESM6_CORE_PIPE_SV
`define BESM6_CORE_PIPE_SV

// Self-contained compile support: the canonical filelist may list these
// modules explicitly, but the existing M1 unit harness compiles core_pipe on
// its own.  Every included file has its own include guard, so listing both
// this file and its dependencies is harmless.
`include "besm6_pkg.sv"
`include "besm6_decoder.sv"
`include "besm6_address_unit.sv"
`include "besm6_alu.sv"
`include "besm6_arch_regs.sv"

module besm6_core_pipe #(
    parameter int FIFO_DEPTH = 4,
    parameter int WORD_W     = 48,
    parameter int ADDR_W     = 15,
    parameter int CNT_W      = $clog2(FIFO_DEPTH + 1),
    parameter int ENTRY_W    = WORD_W + ADDR_W + 2,
    // Compatibility switch for the frozen M1 unit harness, which
    // instantiates this module without the M2 data/retire ports and expects
    // the M1 skeleton control flow (no decode-driven stalls, redirects or
    // commit).  M2 uses LEGACY_M1_SKELETON=0 (the lockstep TB and the
    // lint/synthesis commands in docs/pipeline-m2.md do this explicitly).
    parameter bit LEGACY_M1_SKELETON = 1'b1
) (
    input  logic                   clk,
    input  logic                   rst,
    input  logic                   boot_load_i,
    input  logic [ADDR_W-1:0]      boot_k_i,
    input  logic                   boot_h_i,

    // Pipeline-wide flush/redirect interface.  flush_all_i clears the fetch
    // FIFO and all three stage registers; it does not clear arch_regs (reset
    // does).  redirect_i/ext_skip_half_i are external IF controls.
    input  logic                   flush_all_i,
    input  logic                   redirect_i,
    input  logic [ADDR_W-1:0]      redirect_k_i,
    input  logic                   redirect_h_i,
    input  logic                   ext_skip_half_i,

    // Fetch memory port.
    output logic                   fetch_req_o,
    output logic [ADDR_W-1:0]      fetch_addr_o,
    input  logic                   fetch_ready_i,
    input  logic [WORD_W-1:0]      fetch_data_i,
    input  logic                   fetch_fault_i,

    // Data memory port.  data_req_o is a read request, data_write_o is a
    // committed full-word store (asserted together with retire_o).
    output logic                   data_req_o,
    output logic                   data_write_o,
    output logic [ADDR_W-1:0]      data_addr_o,
    output logic [WORD_W-1:0]      data_wdata_o,
    input  logic                   data_ready_i = 1'b1,
    input  logic [WORD_W-1:0]      data_rdata_i,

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
    output logic                   apply_c_o,
    output logic [224:0]           m_flat_o,
    output logic                   pipe_unsupported_o,
    output logic                   pipe_trap_o,
    output logic                   pipe_fatal_o,
    output logic                   pipe_halted_o
);
    import besm6_pkg::*;

    localparam logic [1:0] FWD_EX   = 2'd1;
    localparam logic [1:0] FWD_WB   = 2'd2;

    wire legacy = LEGACY_M1_SKELETON;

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
    logic                id_ex_operand_read_q;
    logic                id_ex_write_memory_q;
    logic                id_ex_write_a_q;
    logic                id_ex_write_y_q;
    logic                id_ex_write_r_q;
    logic                id_ex_write_m_q;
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
    logic              ex_write_a;
    logic              ex_write_y;
    logic              ex_write_r;
    logic              ex_is_load;
    logic              ex_read_req;

    logic              ex_wb_valid_q;
    logic [23:0]       ex_wb_w_q;
    logic [ADDR_W-1:0] ex_wb_k_q;
    logic              ex_wb_h_q;
    logic              ex_wb_fault_q;
    logic              ex_wb_supported_q;
    logic [OPCODE_W-1:0] ex_wb_opcode_q;
    logic [ADDR_W-1:0]   ex_wb_ea_field_q;
    logic [3:0]          ex_wb_reg_q;
    logic                ex_wb_write_a_q;
    logic                ex_wb_write_y_q;
    logic                ex_wb_write_r_q;

    logic [3:0]          ex_wb_m_write_addr_q;
    logic                ex_wb_m_write_en_q;
    logic                ex_wb_store_q;
    logic [ADDR_W-1:0]   ex_wb_store_addr_q;
    logic [WORD_W-1:0]   ex_wb_store_data_q;
    logic                ex_wb_branch_take_q;
    logic [ADDR_W-1:0]   ex_wb_branch_addr_q;
    logic                ex_wb_load_q;
    logic [WORD_W-1:0]   ex_wb_operand_q;
    logic [2:0]          ex_wb_a_source_q;
    logic [2:0]          ex_wb_y_source_q;
    logic [2:0]          ex_wb_alu_op_q;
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

    logic              fatal_q;
    wire               ex_hold;
    wire               wb_hold;

    // Intentionally unobserved decoder/ALU/arch_regs outputs.  The pipeline
    // uses the architectural state ports, but the submodules also expose
    // observability/status pins that M2 does not consume.
    /* verilator lint_off UNUSEDSIGNAL */
    logic [4:0]  unused_fp_op;
    logic [3:0]  unused_alu_flags_ex;
    logic [3:0]  unused_alu_flags_wb;
    logic [3:0]  unused_alu_hi_ex;
    logic [3:0]  unused_alu_hi_wb;
    logic [1:0]  unused_sup_mode;
    logic [14:0] unused_sup_flags;
    logic [14:0] unused_sup_m26;
    logic [14:0] unused_sup_m27;
    logic [14:0] unused_sup_status;
    logic [14:0] unused_ea;
    logic [23:0] unused_w;
    logic [3:0]  unused_reg_observed;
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

    wire int_redirect      = ex_branch_take && !legacy;
    wire if_redirect       = redirect_i || int_redirect;
    wire [ADDR_W-1:0] if_redirect_k = redirect_i ? redirect_k_i
                                                  : ex_branch_addr;
    wire if_redirect_h     = redirect_i ? redirect_h_i : 1'b0;

    logic                   pipe_hold;
    wire if_stall = hazard_stall_if_o || pipe_hold;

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
        .pop_i(fifo_pop),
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
        .flush_i(flush_all_i),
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
    // younger ID instruction.  flush_all_i clears the FIFO and all stages.
    assign fifo_flush = flush_all_i || hazard_flush_if_id_o;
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
        .fp_op_o(unused_fp_op),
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
    logic                   arch_apply_c;
    logic [224:0]           arch_m_flat;
    logic [ADDR_W-1:0]      m_arch [0:15];

    assign m_arch[0] = {ADDR_W{1'b0}};
    for (genvar mi = 1; mi <= 15; mi++) begin : gen_m_arch
        assign m_arch[mi] = arch_m_flat[(mi-1)*ADDR_W +: ADDR_W];
    end

    // The exact M2 supported opcode set.  Everything else (including FPU,
    // stack forms, extracodes and STOP) is rejected below.
    logic id_opcode_supported;
    always_comb begin
        id_opcode_supported = 1'b0;
        unique case (id_opcode)
            OP_AAX, OP_AEX, OP_AOX,
            OP_XTA, OP_ATX, OP_ITA,
            OP_XTR, OP_NTR,
            OP_ATI, OP_MTJ, OP_J_PLUS_M, OP_VTM, OP_UTM,
            OP_UJ, OP_VJM, OP_VZM, OP_V1M, OP_S36, OP_VLM,
            OP_UZA, OP_U1A:
                id_opcode_supported = 1'b1;
            default:
                id_opcode_supported = 1'b0;
        endcase
    end

    logic id_supported;
    always_comb begin
        id_supported = if_id_valid_q && !if_id_fault_q &&
                       id_opcode_supported &&
                       d_valid && !d_unsupported && !d_trap && !d_halted &&
                       !d_privileged && !d_extracode && !d_fp_active &&
                       !d_write_c &&
                       !d_mem_first_write && !d_mem_read && !d_m15_dec &&
                       !d_m15_inc && !d_write_m_extra &&
                       !d_first_addr_sel && (d_read_addr_sel == 2'd0) &&
                       // The stack-load special case (EA==0, reg=15) also
                       // decrements M15 and is a stack form; M2 rejects it
                       // explicitly instead of silently using M15.
                       !(d_stack_load &&
                         (((id_ea_field +
                            (arch_apply_c ? arch_c : {ADDR_W{1'b0}})) ==
                           {ADDR_W{1'b0}}) &&
                          (id_reg == 4'd15)));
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

    // Address unit: only M[reg] is bypassed here; it is the only M value the
    // unit selects.  m15_i is covered because reg=15 selects the same slot.
    logic [ADDR_W-1:0] m_addr [0:15];
    always_comb begin
        for (int i = 0; i <= 15; i++) begin
            m_addr[i] = m_arch[i];
        end
        if (id_reg != 4'd0) begin
            m_addr[id_reg] = id_m_reg_val;
        end
    end

    logic [ADDR_W-1:0] id_selected_m;
    logic [ADDR_W-1:0] id_ea;
    logic [ADDR_W-1:0] id_c_applied;

    besm6_address_unit u_address (
        .ea_field_i(id_ea_field),
        .reg_i(id_reg),
        .m1_i(m_addr[1]),   .m2_i(m_addr[2]),   .m3_i(m_addr[3]),
        .m4_i(m_addr[4]),   .m5_i(m_addr[5]),   .m6_i(m_addr[6]),
        .m7_i(m_addr[7]),   .m8_i(m_addr[8]),   .m9_i(m_addr[9]),
        .m10_i(m_addr[10]), .m11_i(m_addr[11]), .m12_i(m_addr[12]),
        .m13_i(m_addr[13]), .m14_i(m_addr[14]), .m15_i(m_addr[15]),
        .c_i(arch_c),
        .apply_c_i(arch_apply_c),
        .effective_addr_o(id_ea),
        .selected_m_o(id_selected_m)
    );

    assign id_c_applied = id_ea_field + (arch_apply_c ? arch_c : {ADDR_W{1'b0}});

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

    // Second dynamic M read (M[EA&15] for ITA, M[target] for J+M).  The index
    // is known only after the address unit has resolved EA, hence the two
    // separate hazard ports m0 (reg_field) and m1 (dynamic index).
    always_comb begin
        id_m1_use = 1'b0;
        id_m1_idx = 4'd0;
        if (id_supported && (d_a_source == AS_M_EA)) begin
            id_m1_use = 1'b1;
            id_m1_idx = id_ea[3:0];
        end else if (id_supported && (d_m_source == MS_M_TARGET)) begin
            id_m1_use = 1'b1;
            id_m1_idx = id_c_applied[3:0];
        end else if (id_supported && (d_m_source == MS_M_PLUS_M)) begin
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
            id_use_r = ((d_write_r == 1'b1) &&
                        (id_opcode != OP_XTR) && (id_opcode != OP_NTR)) ||
                       (id_opcode == OP_UZA) || (id_opcode == OP_U1A);
            id_use_c = arch_apply_c;
        end
    end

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
        .ex_we_c_i(1'b0),
        .ex_we_m_i(ex_m_write_en),
        .ex_m_idx_i(ex_m_write_addr),
        .ex_we_m_b_i(1'b0),
        .ex_m_b_idx_i(4'd0),
        .ex_is_load_i(ex_is_load),
        .wb_we_a_i(ex_wb_write_a_q),
        .wb_we_y_i(ex_wb_write_y_q),
        .wb_we_r_i(ex_wb_write_r_q),
        .wb_we_c_i(1'b0),
        .wb_we_m_i(ex_wb_m_write_en_q),
        .wb_m_idx_i(ex_wb_m_write_addr_q),
        .wb_we_m_b_i(1'b0),
        .wb_m_b_idx_i(4'd0),
        .id_use_a_i(id_use_a),
        .id_use_y_i(id_use_y),
        .id_use_r_i(id_use_r),
        .id_use_c_i(id_use_c),
        .id_m0_use_i(id_m0_use),
        .id_m0_idx_i(id_m0_idx),
        .id_m1_use_i(id_m1_use),
        .id_m1_idx_i(id_m1_idx),
        .branch_i(int_redirect || redirect_i || ext_skip_half_i),
        .ext_stall_i(1'b0),
        .commit_flush_i(flush_all_i),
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
    wire ext_redirect_kill = redirect_i || ext_skip_half_i;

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
            id_ex_operand_read_q <= 1'b0;
            id_ex_write_memory_q <= 1'b0;
            id_ex_write_a_q      <= 1'b0;
            id_ex_write_y_q      <= 1'b0;
            id_ex_write_r_q      <= 1'b0;
            id_ex_write_m_q      <= 1'b0;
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
        end else if (flush_all_i || hazard_flush_id_ex_o) begin
            id_ex_valid_q <= 1'b0;
        end else if (ext_redirect_kill) begin
            id_ex_valid_q <= 1'b0;
        end else if (ex_hold) begin
            // Hold the EX instruction while its data port completes.
        end else if (hazard_stall_if_o || hazard_flush_if_id_o) begin
            // Load-use bubble, or the younger ID instruction was killed by a
            // branch resolved in EX.  The branch itself is the current ID/EX
            // value and is still captured by EX/MEM-WB on this same edge.
            id_ex_valid_q <= 1'b0;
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
            id_ex_operand_read_q <= d_operand_read;
            id_ex_write_memory_q <= d_write_memory;
            id_ex_write_a_q      <= d_write_a;
            id_ex_write_y_q      <= d_write_y;
            id_ex_write_r_q      <= d_write_r;
            id_ex_write_m_q      <= d_write_m;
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
        end
    end

    // ---------------------------------------------------------------------
    // EX: ALU, store data, branch resolve, load issue.
    // ---------------------------------------------------------------------
    besm6_alu u_alu_ex (
        .a_i({4'b0000, id_ex_a_q}),
        .b_i(52'd0),
        .carry_in_i(1'b0),
        .op_i(id_ex_alu_op_q),
        .result_o({unused_alu_hi_ex, ex_alu_result}),
        .carry_o(unused_alu_flags_ex[0]),
        .zero_o(unused_alu_flags_ex[1]),
        .negative_o(unused_alu_flags_ex[2]),
        .unsupported_o(unused_alu_flags_ex[3])
    );

    wire ex_ea_zero = (id_ex_ea_q == {ADDR_W{1'b0}});
    assign ex_is_load = !legacy && id_ex_valid_q && id_ex_supported_q &&
                        id_ex_operand_read_q && !ex_ea_zero;
    assign ex_read_req = ex_is_load;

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

        ex_write_a = id_ex_write_a_q && id_ex_valid_q;
        ex_write_y = id_ex_write_y_q && id_ex_valid_q;
        ex_write_r = id_ex_write_r_q && id_ex_valid_q;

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

        // ATX increments M15 only for the architectural stack form; VLM
        // publishes only when its branch condition is true.  This assignment
        // is deliberately after ex_branch_take so it observes the value
        // computed in this evaluation, not the previous one.
        ex_m_write_en = id_ex_valid_q && id_ex_write_m_q &&
                        id_ex_supported_q &&
                        ((id_ex_opcode_q != OP_ATX) || ex_atx_stack) &&
                        ((id_ex_opcode_q != OP_VLM) || ex_branch_take);
    end

    // ---------------------------------------------------------------------
    // EX/MEM-WB register.
    // ---------------------------------------------------------------------
    assign ex_wb_valid_o       = ex_wb_valid_q;
    assign ex_wb_w_o           = ex_wb_w_q;
    assign ex_wb_k_o           = ex_wb_k_q;
    assign ex_wb_h_o           = ex_wb_h_q;
    assign ex_wb_fetch_fault_o = ex_wb_fault_q;

    // MEM-WB cannot commit while a store waits for the memory port.
    wire wb_store          = ex_wb_valid_q && ex_wb_supported_q &&
                             ex_wb_store_q;
    wire wb_store_commit   = wb_store && data_ready_i && !fatal_q;
    wire wb_store_wait     = wb_store && !data_ready_i;
    wire wb_store_nonzero  = (ex_wb_store_addr_q != {ADDR_W{1'b0}});
    wire ex_read_wait      = ex_read_req && !data_ready_i;
    // One data port: a committing nonzero store owns it; an EX read waits
    // one cycle.  A zero-address store is dropped and uses no port.
    wire ex_port_conflict  = ex_read_req && wb_store_commit &&
                             wb_store_nonzero;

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
            ex_wb_reg_q            <= 4'd0;
            ex_wb_write_a_q        <= 1'b0;
            ex_wb_write_y_q        <= 1'b0;
            ex_wb_write_r_q        <= 1'b0;
            ex_wb_m_write_addr_q   <= 4'd0;
            ex_wb_m_write_en_q     <= 1'b0;
            ex_wb_store_q          <= 1'b0;
            ex_wb_store_addr_q     <= {ADDR_W{1'b0}};
            ex_wb_store_data_q     <= {WORD_W{1'b0}};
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
        end else if (flush_all_i || hazard_flush_ex_wb_o) begin
            ex_wb_valid_q <= 1'b0;
        end else if (wb_hold) begin
            // Hold the committing store until memory is ready.
        end else if (ex_hold) begin
            // EX must wait, so MEM-WB takes a bubble after the current
            // instruction (which still commits on this edge).
            ex_wb_valid_q <= 1'b0;
        end else begin
            ex_wb_valid_q          <= id_ex_valid_q;
            ex_wb_w_q              <= id_ex_w_q;
            ex_wb_k_q              <= id_ex_k_q;
            ex_wb_h_q              <= id_ex_h_q;
            ex_wb_fault_q          <= id_ex_fault_q;
            ex_wb_supported_q      <= id_ex_supported_q;
            ex_wb_opcode_q         <= id_ex_opcode_q;
            ex_wb_ea_field_q       <= id_ex_ea_field_q;
            ex_wb_reg_q            <= id_ex_reg_q;
            ex_wb_write_a_q        <= ex_write_a;
            ex_wb_write_y_q        <= ex_write_y;
            ex_wb_write_r_q        <= ex_write_r;
            ex_wb_m_write_addr_q   <= ex_m_write_addr;
            ex_wb_m_write_en_q     <= ex_m_write_en;
            ex_wb_store_q          <= id_ex_write_memory_q;
            ex_wb_store_addr_q     <= id_ex_ea_q;
            ex_wb_store_data_q     <= id_ex_a_q;
            ex_wb_branch_take_q    <= ex_branch_take;
            ex_wb_branch_addr_q    <= ex_branch_addr;
            ex_wb_load_q           <= ex_is_load;
            ex_wb_operand_q        <= ex_read_req ? data_rdata_i : {WORD_W{1'b0}};
            ex_wb_a_source_q       <= id_ex_a_source_q;
            ex_wb_y_source_q       <= id_ex_y_source_q;
            ex_wb_alu_op_q         <= id_ex_alu_op_q;
            ex_wb_a_q              <= id_ex_a_q;
            ex_wb_a_next_q         <= ex_a_next;
            ex_wb_y_next_q         <= ex_y_next;
            ex_wb_r_next_q         <= ex_r_next;
            ex_wb_m_next_q         <= ex_m_next;
        end
    end

    // ---------------------------------------------------------------------
    // MEM-WB: load-result completion, store commit and single commit point.
    // ---------------------------------------------------------------------
    assign wb_operand = ex_wb_load_q ? ex_wb_operand_q : {WORD_W{1'b0}};

    // The WB ALU uses the latched A of the owning instruction, not the
    // architectural A (which is committed on this same edge).
    besm6_alu u_alu_wb (
        .a_i({4'b0000, ex_wb_a_q}),
        .b_i({4'b0000, wb_operand}),
        .carry_in_i(1'b0),
        .op_i(ex_wb_alu_op_q),
        .result_o({unused_alu_hi_wb, wb_alu_result}),
        .carry_o(unused_alu_flags_wb[0]),
        .zero_o(unused_alu_flags_wb[1]),
        .negative_o(unused_alu_flags_wb[2]),
        .unsupported_o(unused_alu_flags_wb[3])
    );

    assign wb_m_next = ex_wb_m_next_q;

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
    end

    // ---------------------------------------------------------------------
    // Architectural state: the only write point.
    // ---------------------------------------------------------------------
    logic [63:0] retired_q;
    logic        unsupported_seen_q;
    logic        trap_seen_q;

    wire wb_unsupported_hit = !legacy && ex_wb_valid_q &&
                              !ex_wb_supported_q;
    wire wb_commit = !legacy && ex_wb_valid_q && ex_wb_supported_q &&
                     !fatal_q && !flush_all_i &&
                     (!ex_wb_store_q || data_ready_i);
    wire retire = wb_commit;

    assign retired_o = retired_q;
    assign retire_o  = retire;
    assign pipe_fatal_o       = fatal_q;
    assign pipe_unsupported_o = unsupported_seen_q;
    assign pipe_trap_o        = trap_seen_q;
    assign pipe_halted_o      = 1'b0;

    // Store port arbitration: a committing store owns the single data port.
    assign data_write_o = wb_store_commit && wb_store_nonzero && !legacy;
    assign data_req_o   = ex_read_req && !data_write_o && !fatal_q;
    assign data_addr_o  = data_write_o ? ex_wb_store_addr_q : id_ex_ea_q;
    assign data_wdata_o = ex_wb_store_data_q;

    // A latched trap stops architectural commit (see wb_commit) but keeps
    // the fetch/execute machinery running so a debug flush or redirect can
    // still be observed.  It does not create a silent NOP: no register,
    // memory or retired_o update happens after the trap.
    assign wb_hold = (wb_store_wait || fatal_q) && !legacy;
    assign ex_hold = (ex_read_wait || ex_port_conflict || fatal_q) &&
                     !legacy;
    assign pipe_hold = ex_hold || wb_hold;

    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            retired_q            <= 64'd0;
            fatal_q              <= 1'b0;
            unsupported_seen_q   <= 1'b0;
            trap_seen_q          <= 1'b0;
        end else if (flush_all_i) begin
            // Debug flush: clear stage valids, keep architectural retired_o.
            fatal_q            <= 1'b0;
            unsupported_seen_q <= 1'b0;
            trap_seen_q        <= 1'b0;
        end else begin
            if (retire)
                retired_q <= retired_q + 64'd1;
            if (wb_unsupported_hit) begin
                fatal_q            <= 1'b1;
                unsupported_seen_q <= 1'b1;
                trap_seen_q        <= 1'b1;
            end
        end
    end

    besm6_arch_regs u_regs (
        .clk(clk),
        .rst(rst),
        .clear_i(1'b0),
        .boot_load_i(boot_load_i),
        .boot_k_i(boot_k_i),
        .boot_h_i(boot_h_i),
        .fetch_capture_i(retire),
        .retire_i(retire),
        .w_i(ex_wb_w_q),
        .ea_field_i(ex_wb_ea_field_q),
        .reg_i(ex_wb_reg_q),
        .a_next_i(wb_a_next),
        .y_next_i(wb_y_next),
        .r_next_i(wb_r_next),
        .c_next_i({ADDR_W{1'b0}}),
        .m_next_i(wb_m_next),
        .m_write_addr_i(ex_wb_m_write_addr_q),
        .m_write_i(ex_wb_m_write_en_q),
        .m_next_b_i({ADDR_W{1'b0}}),
        .m_write_addr_b_i(4'd0),
        .m_write_b_i(1'b0),
        .write_a_i(ex_wb_write_a_q && ex_wb_supported_q),
        .write_y_i(ex_wb_write_y_q && ex_wb_supported_q),
        .write_r_i(ex_wb_write_r_q && ex_wb_supported_q),
        .write_c_i(1'b0),
        .branch_take_i(ex_wb_branch_take_q && ex_wb_supported_q),
        .branch_addr_i(ex_wb_branch_addr_q),
        .ext_skip_half_i(1'b0),
        .intercept_take_i(1'b0),
        .intercept_addr_i({ADDR_W{1'b0}}),
        .dbg_abort_i(1'b0),
        .dbg_abort_addr_i({ADDR_W{1'b0}}),
        .dbg_hold_apply_c_i(1'b0),
        .irq_take_i(1'b0),
        .irq_vector_i(9'd0),
        .sup_ext_entry_i(1'b0),
        .sup_ret_take_i(1'b0),
        .sup_ret_reg_i(4'd0),
        .sup_mode_o(unused_sup_mode),
        .sup_saved_flags_o(unused_sup_flags),
        .sup_m26_o(unused_sup_m26),
        .sup_m27_o(unused_sup_m27),
        .sup_status_o(unused_sup_status),
        .a_o(a_o),
        .y_o(y_o),
        .r_o(r_o),
        .k_o(k_o),
        .h_o(h_o),
        .c_o(c_o),
        .apply_c_o(apply_c_o),
        .ea_o(unused_ea),
        .w_o(unused_w),
        .reg_observed_o(unused_reg_observed),
        .m_flat_o(m_flat_o)
    );

    assign arch_a       = a_o;
    assign arch_y       = y_o;
    assign arch_r       = r_o;
    assign arch_c       = c_o;
    assign arch_apply_c = apply_c_o;
    assign arch_m_flat  = m_flat_o;
endmodule

`endif  // BESM6_CORE_PIPE_SV
