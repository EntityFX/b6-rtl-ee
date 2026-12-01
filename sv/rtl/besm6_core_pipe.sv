// Structural four-stage pipeline skeleton (M1).
//
// Stage layout matches docs/pipeline-plan.md section 2:
//
//   IF  -> IF/ID -> ID -> ID/EX -> EX -> EX/MEM-WB -> MEM-WB
//
// M1 implements the reusable fetch path only:
//
//   * besm6_pipe_if owns the speculative fetch PC {if_pc_k, if_pc_h};
//   * besm6_fetch_fifo buffers fetched words (depth 4 by default);
//   * the IF/ID, ID/EX and EX/MEM-WB registers carry the plan's M1 fields
//     (valid, W/K/H, word address, fetch fault, predicted next PC);
//   * besm6_pipe_hazard is instantiated and wired to the stage boundaries.
//
// The decoder, address unit, ALU/FPU, memory transaction, register read and
// commit logic are deliberately NOT implemented.  They are M2/M3 TODOs and
// are marked below.  Because the ID source/EX destination ports are tied off
// (no decode yet), the hazard unit currently produces no stalls or forwards;
// the unit itself is fully tested through sv/tb/besm6_pipe_units_tb.sv.
//
// This module is not listed in sv/rtl/besm6_rtl.f and is not wired into any
// SoC or filelist.  It exists to prove elaboration and to pin the interfaces.
`ifndef BESM6_CORE_PIPE_SV
`define BESM6_CORE_PIPE_SV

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

    // Pipeline-wide flush/redirect interface.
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

    // Self-modifying store invalidation from MEM-WB (M3 owner).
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

    // ID/EX stage (instruction in EX).  M2 fills in decode/EA/operands.
    output logic                   id_ex_valid_o,
    output logic [23:0]            id_ex_w_o,
    output logic [ADDR_W-1:0]      id_ex_k_o,
    output logic                   id_ex_h_o,
    output logic                   id_ex_fetch_fault_o,

    // EX/MEM-WB stage (instruction at commit).  M3 fills in commit state.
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
    output logic [1:0]             fwd_m1_o
);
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

    // Entry layout: {word[47:0], word_addr[14:0], h, fetch_fault}.
    localparam int FIFO_ADDR_LSB = 2;
    localparam int FIFO_WORD_LSB = ADDR_W + 2;

    assign fifo_word      = fifo_head[FIFO_WORD_LSB +: WORD_W];
    assign fifo_word_addr = fifo_head[FIFO_ADDR_LSB +: ADDR_W];
    assign fifo_half      = fifo_head[1];
    assign fifo_fault     = fifo_head[0];

    wire  branch_redirect = redirect_i || ext_skip_half_i;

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
        .redirect_i(redirect_i),
        .redirect_k_i(redirect_k_i),
        .redirect_h_i(redirect_h_i),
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

    // A branch/vector redirect also discards every younger FIFO entry.
    // flush_all_i clears the FIFO and all three stage registers.
    assign fifo_flush = flush_all_i || hazard_flush_if_id_o;
    assign fifo_pop   = !fifo_empty_o && !fifo_flush && !hazard_stall_if_o;

    // ---------------------------------------------------------------------
    // Hazard unit.  The ID source and EX/WB destination fields are M2 TODOs:
    // until the decoder exists they are tied to "no source, no write", so the
    // skeleton never falsely stalls or forwards.
    // ---------------------------------------------------------------------
    besm6_pipe_hazard u_hazard (
        .id_valid_i(if_id_valid_o),
        .ex_valid_i(id_ex_valid_o),
        .wb_valid_i(ex_wb_valid_o),
        .ex_we_a_i(1'b0),          // TODO(M2): decoder write enables
        .ex_we_y_i(1'b0),
        .ex_we_r_i(1'b0),
        .ex_we_c_i(1'b0),
        .ex_we_m_i(1'b0),
        .ex_m_idx_i(4'd0),
        .ex_we_m_b_i(1'b0),
        .ex_m_b_idx_i(4'd0),
        .ex_is_load_i(1'b0),       // TODO(M2): load/AS_MEMORY/XTR readiness
        .wb_we_a_i(1'b0),          // TODO(M3): commit write enables
        .wb_we_y_i(1'b0),
        .wb_we_r_i(1'b0),
        .wb_we_c_i(1'b0),
        .wb_we_m_i(1'b0),
        .wb_m_idx_i(4'd0),
        .wb_we_m_b_i(1'b0),
        .wb_m_b_idx_i(4'd0),
        .id_use_a_i(1'b0),         // TODO(M2): decoder source selectors
        .id_use_y_i(1'b0),
        .id_use_r_i(1'b0),
        .id_use_c_i(1'b0),
        .id_m0_use_i(1'b0),
        .id_m0_idx_i(4'd0),
        .id_m1_use_i(1'b0),
        .id_m1_idx_i(4'd0),
        .branch_i(branch_redirect),
        .ext_stall_i(1'b0),        // TODO(M3): extracode boundary busy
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
        end else if (hazard_stall_if_o) begin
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
    // ID/EX register.  M2 TODO: decode W, build EA, read A/Y/R/C/M, apply
    // forwarding and carry all decoder controls in this register.
    // ---------------------------------------------------------------------
    logic              id_ex_valid_q;
    logic [23:0]       id_ex_w_q;
    logic [ADDR_W-1:0] id_ex_k_q;
    logic              id_ex_h_q;
    logic              id_ex_fault_q;

    assign id_ex_valid_o       = id_ex_valid_q;
    assign id_ex_w_o           = id_ex_w_q;
    assign id_ex_k_o           = id_ex_k_q;
    assign id_ex_h_o           = id_ex_h_q;
    assign id_ex_fetch_fault_o = id_ex_fault_q;

    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            id_ex_valid_q <= 1'b0;
            id_ex_w_q     <= 24'd0;
            id_ex_k_q     <= {ADDR_W{1'b0}};
            id_ex_h_q     <= 1'b0;
            id_ex_fault_q <= 1'b0;
        end else if (flush_all_i || hazard_flush_id_ex_o) begin
            id_ex_valid_q <= 1'b0;
        end else if (hazard_stall_if_o || hazard_flush_if_id_o) begin
            // Load-use/extracode freeze inserts a bubble in EX; a branch
            // redirect also kills the younger ID instruction.
            id_ex_valid_q <= 1'b0;
        end else if (if_id_valid_q) begin
            id_ex_valid_q <= 1'b1;
            id_ex_w_q     <= if_id_w_q;
            id_ex_k_q     <= if_id_k_q;
            id_ex_h_q     <= if_id_h_q;
            id_ex_fault_q <= if_id_fault_q;
        end else begin
            id_ex_valid_q <= 1'b0;
        end
    end

    // ---------------------------------------------------------------------
    // EX/MEM-WB register.  M3 TODO: carry results, destinations, branch and
    // extracode decisions; publish architectural state only here at commit.
    // ---------------------------------------------------------------------
    logic              ex_wb_valid_q;
    logic [23:0]       ex_wb_w_q;
    logic [ADDR_W-1:0] ex_wb_k_q;
    logic              ex_wb_h_q;
    logic              ex_wb_fault_q;

    assign ex_wb_valid_o       = ex_wb_valid_q;
    assign ex_wb_w_o           = ex_wb_w_q;
    assign ex_wb_k_o           = ex_wb_k_q;
    assign ex_wb_h_o           = ex_wb_h_q;
    assign ex_wb_fetch_fault_o = ex_wb_fault_q;

    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            ex_wb_valid_q <= 1'b0;
            ex_wb_w_q     <= 24'd0;
            ex_wb_k_q     <= {ADDR_W{1'b0}};
            ex_wb_h_q     <= 1'b0;
            ex_wb_fault_q <= 1'b0;
        end else if (flush_all_i || hazard_flush_ex_wb_o) begin
            ex_wb_valid_q <= 1'b0;
        end else begin
            ex_wb_valid_q <= id_ex_valid_q;
            if (id_ex_valid_q) begin
                ex_wb_w_q     <= id_ex_w_q;
                ex_wb_k_q     <= id_ex_k_q;
                ex_wb_h_q     <= id_ex_h_q;
                ex_wb_fault_q <= id_ex_fault_q;
            end
        end
    end

    // TODO(M2): decode/EA/register read + ALU/FPU + load issue.
    // TODO(M3): MEM-WB commit, store queue, STI second M port, branch/H/
    //           ext_skip_half, precise interrupts, lockstep trace.
endmodule

`endif  // BESM6_CORE_PIPE_SV
