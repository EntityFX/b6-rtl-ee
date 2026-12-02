// Formal wrapper for the four-stage pipeline hazard/forwarding unit
// (synth/formal/besm6_pipe_hazard_fv_top.sv).
//
// Scope: this harness instantiates the real combinational `besm6_pipe_hazard`
// used by `besm6_core_pipe` and drives every input freely.  It proves the
// unit's forwarding priority, load-use/C stall policy, and flush policy.  It
// does not prove the surrounding core stages, the actual bubble insertion in
// ID/EX, or commit/retire; those remain future work.
//
// The key properties are:
//
//   * EX has priority over MEM-WB: a raw EX hit selects EX when EX is ready,
//     and selects nothing (never the older MEM-WB value) when EX is load-like;
//   * a load-use or C-writer raw hit inserts a one-cycle stall (ID and IF
//     stalled, no flush) when no higher-priority flush applies;
//   * a taken branch flushes IF/ID only, because the branch itself is in ID/EX
//     and must still reach MEM-WB; a commit flush clears all three stages;
//   * ext_stall freezes ID and IF without flushing.
//
// The RTL unit is combinational, so a local reset counter is only used to give
// the formal engines a well-defined start; it does not gate any RTL state.
`default_nettype none
`ifndef BESM6_PIPE_HAZARD_FV_TOP_SV
`define BESM6_PIPE_HAZARD_FV_TOP_SV

module besm6_pipe_hazard_fv_top (
    input  logic       clk,

    // Stage valids.
    input  logic       id_valid_i,
    input  logic       ex_valid_i,
    input  logic       wb_valid_i,

    // EX destination write ports.
    input  logic       ex_we_a_i,
    input  logic       ex_we_y_i,
    input  logic       ex_we_r_i,
    input  logic       ex_we_c_i,
    input  logic       ex_we_m_i,
    input  logic [3:0] ex_m_idx_i,
    input  logic       ex_we_m_b_i,
    input  logic [3:0] ex_m_b_idx_i,
    input  logic       ex_is_load_i,

    // MEM-WB destination write ports.
    input  logic       wb_we_a_i,
    input  logic       wb_we_y_i,
    input  logic       wb_we_r_i,
    input  logic       wb_we_c_i,
    input  logic       wb_we_m_i,
    input  logic [3:0] wb_m_idx_i,
    input  logic       wb_we_m_b_i,
    input  logic [3:0] wb_m_b_idx_i,

    // ID source requirements.
    input  logic       id_use_a_i,
    input  logic       id_use_y_i,
    input  logic       id_use_r_i,
    input  logic       id_use_c_i,
    input  logic       id_m0_use_i,
    input  logic [3:0] id_m0_idx_i,
    input  logic       id_m1_use_i,
    input  logic [3:0] id_m1_idx_i,

    // Control.
    input  logic       branch_i,
    input  logic       ext_stall_i,
    input  logic       commit_flush_i
);
    localparam logic [1:0] FWD_NONE = 2'd0;
    localparam logic [1:0] FWD_EX   = 2'd1;
    localparam logic [1:0] FWD_WB   = 2'd2;

    logic [1:0] fwd_a_o;
    logic [1:0] fwd_y_o;
    logic [1:0] fwd_r_o;
    logic [1:0] fwd_c_o;
    logic [1:0] fwd_m0_o;
    logic [1:0] fwd_m1_o;
    logic       stall_id_o;
    logic       stall_if_o;
    logic       flush_if_id_o;
    logic       flush_id_ex_o;
    logic       flush_ex_wb_o;

    besm6_pipe_hazard dut (
        .id_valid_i(id_valid_i),
        .ex_valid_i(ex_valid_i),
        .wb_valid_i(wb_valid_i),
        .ex_we_a_i(ex_we_a_i),
        .ex_we_y_i(ex_we_y_i),
        .ex_we_r_i(ex_we_r_i),
        .ex_we_c_i(ex_we_c_i),
        .ex_we_m_i(ex_we_m_i),
        .ex_m_idx_i(ex_m_idx_i),
        .ex_we_m_b_i(ex_we_m_b_i),
        .ex_m_b_idx_i(ex_m_b_idx_i),
        .ex_is_load_i(ex_is_load_i),
        .wb_we_a_i(wb_we_a_i),
        .wb_we_y_i(wb_we_y_i),
        .wb_we_r_i(wb_we_r_i),
        .wb_we_c_i(wb_we_c_i),
        .wb_we_m_i(wb_we_m_i),
        .wb_m_idx_i(wb_m_idx_i),
        .wb_we_m_b_i(wb_we_m_b_i),
        .wb_m_b_idx_i(wb_m_b_idx_i),
        .id_use_a_i(id_use_a_i),
        .id_use_y_i(id_use_y_i),
        .id_use_r_i(id_use_r_i),
        .id_use_c_i(id_use_c_i),
        .id_m0_use_i(id_m0_use_i),
        .id_m0_idx_i(id_m0_idx_i),
        .id_m1_use_i(id_m1_use_i),
        .id_m1_idx_i(id_m1_idx_i),
        .branch_i(branch_i),
        .ext_stall_i(ext_stall_i),
        .commit_flush_i(commit_flush_i),
        .fwd_a_o(fwd_a_o),
        .fwd_y_o(fwd_y_o),
        .fwd_r_o(fwd_r_o),
        .fwd_c_o(fwd_c_o),
        .fwd_m0_o(fwd_m0_o),
        .fwd_m1_o(fwd_m1_o),
        .stall_id_o(stall_id_o),
        .stall_if_o(stall_if_o),
        .flush_if_id_o(flush_if_id_o),
        .flush_id_ex_o(flush_id_ex_o),
        .flush_ex_wb_o(flush_ex_wb_o)
    );

    // Local reset counter: only defines the start of assertion sampling.
    logic [3:0] reset_cnt;
    logic       rst;

    initial reset_cnt = 4'd0;
    always_ff @(posedge clk) begin
        if (reset_cnt != 4'd7)
            reset_cnt <= reset_cnt + 4'd1;
    end
    assign rst = (reset_cnt != 4'd7);

    // Raw destination matches, mirroring the RTL's own source requirements.
    function automatic logic m_hit(
        input logic       we,
        input logic [3:0] dst_idx,
        input logic       src_use,
        input logic [3:0] src_idx
    );
        m_hit = we && src_use && (dst_idx != 4'd0) && (src_idx != 4'd0) &&
                (dst_idx == src_idx);
    endfunction

    logic id_a_use;
    logic id_y_use;
    logic id_r_use;
    logic id_c_use;
    logic id_m0_use;
    logic id_m1_use;
    logic ex_a_hit;
    logic ex_y_hit;
    logic ex_r_hit;
    logic ex_c_hit;
    logic ex_m0_hit;
    logic ex_m1_hit;
    logic wb_a_hit;
    logic wb_y_hit;
    logic wb_r_hit;
    logic wb_c_hit;
    logic wb_m0_hit;
    logic wb_m1_hit;
    logic any_ex_load_hit;
    logic stall_use;

    assign id_a_use  = id_valid_i && id_use_a_i;
    assign id_y_use  = id_valid_i && id_use_y_i;
    assign id_r_use  = id_valid_i && id_use_r_i;
    assign id_c_use  = id_valid_i && id_use_c_i;
    assign id_m0_use = id_valid_i && id_m0_use_i && (id_m0_idx_i != 4'd0);
    assign id_m1_use = id_valid_i && id_m1_use_i && (id_m1_idx_i != 4'd0);

    assign ex_a_hit  = ex_valid_i && ex_we_a_i && id_a_use;
    assign ex_y_hit  = ex_valid_i && ex_we_y_i && id_y_use;
    assign ex_r_hit  = ex_valid_i && ex_we_r_i && id_r_use;
    assign ex_c_hit  = ex_valid_i && ex_we_c_i && id_c_use;
    assign ex_m0_hit = m_hit(ex_we_m_i, ex_m_idx_i, id_m0_use, id_m0_idx_i) ||
                       m_hit(ex_we_m_b_i, ex_m_b_idx_i, id_m0_use, id_m0_idx_i);
    assign ex_m1_hit = m_hit(ex_we_m_i, ex_m_idx_i, id_m1_use, id_m1_idx_i) ||
                       m_hit(ex_we_m_b_i, ex_m_b_idx_i, id_m1_use, id_m1_idx_i);

    assign wb_a_hit  = wb_valid_i && wb_we_a_i && id_a_use;
    assign wb_y_hit  = wb_valid_i && wb_we_y_i && id_y_use;
    assign wb_r_hit  = wb_valid_i && wb_we_r_i && id_r_use;
    assign wb_c_hit  = wb_valid_i && wb_we_c_i && id_c_use;
    assign wb_m0_hit = m_hit(wb_we_m_i, wb_m_idx_i, id_m0_use, id_m0_idx_i) ||
                       m_hit(wb_we_m_b_i, wb_m_b_idx_i, id_m0_use, id_m0_idx_i);
    assign wb_m1_hit = m_hit(wb_we_m_i, wb_m_idx_i, id_m1_use, id_m1_idx_i) ||
                       m_hit(wb_we_m_b_i, wb_m_b_idx_i, id_m1_use, id_m1_idx_i);

    assign any_ex_load_hit = ex_a_hit || ex_y_hit || ex_r_hit ||
                             ex_m0_hit || ex_m1_hit;
    assign stall_use = ex_valid_i && id_valid_i &&
                       ((ex_is_load_i && any_ex_load_hit) || ex_c_hit);

    always_ff @(posedge clk) begin
        if (!rst) begin
            // A/Y/R forwarding priority.  EX wins when ready; a load-like EX
            // producer must select nothing, never the older MEM-WB value.
            if (id_a_use && ex_a_hit) begin
                if (!ex_is_load_i) begin
                    p_fwd_a_ex_priority: assert (fwd_a_o == FWD_EX);
                end else begin
                    p_fwd_a_load_no_wb: assert (fwd_a_o == FWD_NONE);
                end
            end
            if (id_a_use && !ex_a_hit && wb_a_hit) begin
                p_fwd_a_wb_fallback: assert (fwd_a_o == FWD_WB);
            end
            if (!id_a_use) begin
                p_fwd_a_none_unused: assert (fwd_a_o == FWD_NONE);
            end
            if (fwd_a_o == FWD_WB) begin
                p_fwd_a_wb_requires_older: assert (
                    id_a_use && wb_a_hit && !ex_a_hit);
            end

            if (id_y_use && ex_y_hit) begin
                if (!ex_is_load_i) begin
                    p_fwd_y_ex_priority: assert (fwd_y_o == FWD_EX);
                end else begin
                    p_fwd_y_load_no_wb: assert (fwd_y_o == FWD_NONE);
                end
            end
            if (id_y_use && !ex_y_hit && wb_y_hit) begin
                p_fwd_y_wb_fallback: assert (fwd_y_o == FWD_WB);
            end
            if (!id_y_use) begin
                p_fwd_y_none_unused: assert (fwd_y_o == FWD_NONE);
            end

            if (id_r_use && ex_r_hit) begin
                if (!ex_is_load_i) begin
                    p_fwd_r_ex_priority: assert (fwd_r_o == FWD_EX);
                end else begin
                    p_fwd_r_load_no_wb: assert (fwd_r_o == FWD_NONE);
                end
            end
            if (id_r_use && !ex_r_hit && wb_r_hit) begin
                p_fwd_r_wb_fallback: assert (fwd_r_o == FWD_WB);
            end
            if (!id_r_use) begin
                p_fwd_r_none_unused: assert (fwd_r_o == FWD_NONE);
            end

            // C is commit-time state: an EX C writer stalls and must never
            // select EX, nor fall through to the older MEM-WB value.
            p_fwd_c_never_ex: assert (fwd_c_o != FWD_EX);
            if (id_c_use && ex_c_hit) begin
                p_fwd_c_ex_hit_none: assert (fwd_c_o == FWD_NONE);
            end
            if (id_c_use && !ex_c_hit && wb_c_hit) begin
                p_fwd_c_wb_fallback: assert (fwd_c_o == FWD_WB);
            end
            if (!id_c_use) begin
                p_fwd_c_none_unused: assert (fwd_c_o == FWD_NONE);
            end

            // M ports.  Index zero is constant zero and is never forwarded.
            if (id_m0_use && ex_valid_i && ex_m0_hit) begin
                if (!ex_is_load_i) begin
                    p_fwd_m0_ex_priority: assert (fwd_m0_o == FWD_EX);
                end else begin
                    p_fwd_m0_load_no_wb: assert (fwd_m0_o == FWD_NONE);
                end
            end
            if (id_m0_use && !ex_m0_hit && wb_m0_hit) begin
                p_fwd_m0_wb_fallback: assert (fwd_m0_o == FWD_WB);
            end
            if (!id_m0_use) begin
                p_fwd_m0_none: assert (fwd_m0_o == FWD_NONE);
            end

            if (id_m1_use && ex_valid_i && ex_m1_hit) begin
                if (!ex_is_load_i) begin
                    p_fwd_m1_ex_priority: assert (fwd_m1_o == FWD_EX);
                end else begin
                    p_fwd_m1_load_no_wb: assert (fwd_m1_o == FWD_NONE);
                end
            end
            if (id_m1_use && !ex_m1_hit && wb_m1_hit) begin
                p_fwd_m1_wb_fallback: assert (fwd_m1_o == FWD_WB);
            end
            if (!id_m1_use) begin
                p_fwd_m1_none: assert (fwd_m1_o == FWD_NONE);
            end

            // Stall/flush policy.  commit_flush has the highest priority,
            // then branch (which flushes only the younger IF/ID stage), then
            // ext_stall, then the load-use/C-writer stall.
            if (commit_flush_i) begin
                p_commit_flush_all: assert (
                    flush_if_id_o && flush_id_ex_o && flush_ex_wb_o &&
                    !stall_id_o && !stall_if_o);
            end else if (branch_i) begin
                p_branch_flush_if_id_only: assert (
                    flush_if_id_o && !flush_id_ex_o && !flush_ex_wb_o &&
                    !stall_id_o && !stall_if_o);
            end else if (ext_stall_i) begin
                p_ext_stall_freezes: assert (
                    stall_id_o && stall_if_o &&
                    !flush_if_id_o && !flush_id_ex_o && !flush_ex_wb_o);
            end else if (stall_use) begin
                p_stall_freezes: assert (
                    stall_id_o && stall_if_o &&
                    !flush_if_id_o && !flush_id_ex_o && !flush_ex_wb_o);
            end else begin
                p_idle_no_action: assert (
                    !stall_id_o && !stall_if_o &&
                    !flush_if_id_o && !flush_id_ex_o && !flush_ex_wb_o);
            end

            // A load-use raw hit inserts a real stall when no higher-priority
            // control applies (the core's ID/EX bubble comes from this pair).
            if (!commit_flush_i && !branch_i && !ext_stall_i &&
                ex_valid_i && id_valid_i && ex_is_load_i &&
                any_ex_load_hit) begin
                p_load_use_stalls: assert (stall_id_o && stall_if_o);
            end
            if (!commit_flush_i && !branch_i && !ext_stall_i && ex_c_hit) begin
                p_c_writer_stalls: assert (stall_id_o && stall_if_o);
            end

            // No stall or flush without the matching cause.
            if (stall_id_o) begin
                p_stall_has_cause: assert (
                    !commit_flush_i && !branch_i &&
                    (ext_stall_i || stall_use));
            end
            if (flush_if_id_o || flush_id_ex_o || flush_ex_wb_o) begin
                p_flush_has_cause: assert (commit_flush_i || branch_i);
            end

            // FWD_EX is only legal for a ready EX producer.
            if (fwd_a_o == FWD_EX) begin
                p_fwd_a_ex_ready: assert (ex_a_hit && !ex_is_load_i);
            end
            if (fwd_y_o == FWD_EX) begin
                p_fwd_y_ex_ready: assert (ex_y_hit && !ex_is_load_i);
            end
            if (fwd_r_o == FWD_EX) begin
                p_fwd_r_ex_ready: assert (ex_r_hit && !ex_is_load_i);
            end

            // Covers show the assumption-free environment reaches each
            // interesting decision.
            cover (stall_id_o && ex_is_load_i);
            cover (stall_id_o && ex_c_hit);
            cover (branch_i && !commit_flush_i);
            cover (commit_flush_i);
            cover (ext_stall_i && !commit_flush_i && !branch_i);
            cover (fwd_a_o == FWD_EX);
            cover (fwd_a_o == FWD_WB);
            cover (fwd_c_o == FWD_WB);
            cover (fwd_m0_o == FWD_EX);
            cover (flush_id_ex_o && flush_ex_wb_o);
        end
    end
endmodule

`endif  // BESM6_PIPE_HAZARD_FV_TOP_SV
`default_nettype wire
