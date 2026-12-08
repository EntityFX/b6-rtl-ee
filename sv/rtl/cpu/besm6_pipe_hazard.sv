// Hazard and forwarding decision unit for the pipeline (M1 four-stage;
// M3.1 adds the EX1 producer stage in front of the EX1/EX2 register).
//
// This module is combinational and contains no state.  It answers two
// questions for the pipeline controller:
//
//   * which ID source must be bypassed from EX2 (the EX1/EX2 register) or
//     from MEM-WB;
//   * whether ID/IF must stall or be flushed.
//
// M3.1: `ex_*` inputs describe EX2 (registered, forwardable unless
// load-like); the `e1_*` inputs describe EX1 (combinational, never
// forwardable).  A dependency on EX1 therefore stalls exactly one cycle
// before the producer reaches EX2.
//
// Forward-select encoding (2 bits, also documented in docs/pipeline.md):
//
//   FWD_NONE = 2'd0 : use the value read from besm6_arch_regs
//   FWD_EX   = 2'd1 : use the EX-stage result (youngest producer)
//   FWD_WB   = 2'd2 : use the MEM-WB stage result (older producer)
//
// Priority and the "youngest producer" rule follow docs/pipeline.md
// section 4:
//
//   * A raw hit in EX always beats a hit in MEM-WB, even when the EX
//     producer is not ready.  If EX is a load (or any producer whose result
//     is only final at MEM-WB), ID stalls; it must not consume the older
//     MEM-WB value.
//   * EX2 is assumed forwardable unless `ex_is_load_i` says otherwise.
//     M2 will widen this into per-destination readiness for AS_MEMORY A,
//     XTR R, FPU/extracode results; the port names stay stable and the
//     extra information can be added as additional `ex_*_ready_i` inputs.
//   * EX1 has no registered result, so any ID dependency on an EX1
//     destination stalls one cycle (the producer then becomes EX2).
//   * C/ApplyC are commit-time state in the current core.  C is never
//     forwarded from EX; a UTC/WTC writer in EX causes exactly one ID stall,
//     and a MEM-WB C writer forwards normally.
//   * M has two write ports (STI commits M15 and M[eff&15] together).  Both
//     EX ports and both MEM-WB ports are compared against each M source
//     index.  M0 is constant zero and is never written or forwarded.
//
// Flush/stall policy (highest priority first):
//
//   * commit_flush_i : interrupt/fault/clear at MEM-WB.  Flush IF/ID,
//                      ID/EX and EX/MEM-WB.  No stall.
//   * branch_i       : a taken branch or vector resolved in EX.  The branch
//                      itself is in ID/EX and must reach MEM-WB, so only
//                      IF/ID (the younger ID instruction) is flushed here.
//                      The core also clears the fetch FIFO and redirects IF.
//   * ext_stall_i    : extracode boundary busy.  Freeze IF and ID without
//                      losing state (both stalls, no flushes).
//   * load/RAW stall : freeze IF/ID and insert one bubble into ID/EX.
//
// The stage valids are inputs: a disabled or empty producer must not create a
// false priority hit or a false stall.
`ifndef BESM6_PIPE_HAZARD_SV
`define BESM6_PIPE_HAZARD_SV

module besm6_pipe_hazard (
    // Stage valids.
    input  logic        id_valid_i,
    input  logic        ex_valid_i,
    input  logic        wb_valid_i,

    // EX (younger) destination write ports.
    input  logic        ex_we_a_i,
    input  logic        ex_we_y_i,
    input  logic        ex_we_r_i,
    input  logic        ex_we_c_i,
    input  logic        ex_we_m_i,
    input  logic [3:0]  ex_m_idx_i,
    input  logic        ex_we_m_b_i,
    input  logic [3:0]  ex_m_b_idx_i,
    input  logic        ex_is_load_i,

    // EX1 (the stage before the new EX1/EX2 register) destination ports.  An
    // instruction still in EX1 has not reached the register yet, so its result
    // cannot be forwarded; any ID dependency on it stalls exactly one cycle.
    // These inputs default to inactive so the standalone hazard unit tests
    // (and any older instantiation) keep their four-stage behaviour.
    input  logic        e1_valid_i = 1'b0,
    input  logic        e1_we_a_i = 1'b0,
    input  logic        e1_we_y_i = 1'b0,
    input  logic        e1_we_r_i = 1'b0,
    input  logic        e1_we_c_i = 1'b0,
    input  logic        e1_we_m_i = 1'b0,
    input  logic [3:0]  e1_m_idx_i = 4'd0,
    input  logic        e1_we_m_b_i = 1'b0,
    input  logic [3:0]  e1_m_b_idx_i = 4'd0,

    // MEM-WB (older) destination write ports.
    input  logic        wb_we_a_i,
    input  logic        wb_we_y_i,
    input  logic        wb_we_r_i,
    input  logic        wb_we_c_i,
    input  logic        wb_we_m_i,
    input  logic [3:0]  wb_m_idx_i,
    input  logic        wb_we_m_b_i,
    input  logic [3:0]  wb_m_b_idx_i,
    // MEM-WB result readiness.  A multi-cycle FPU producer owns MEM-WB while
    // its result is not final; a younger consumer must wait instead of
    // forwarding a stale WB value.  Always 1 for every non-FPU producer.
    input  logic        wb_ready_i = 1'b1,

    // ID source requirements.
    input  logic        id_use_a_i,
    input  logic        id_use_y_i,
    input  logic        id_use_r_i,
    input  logic        id_use_c_i,
    input  logic        id_m0_use_i,
    input  logic [3:0]  id_m0_idx_i,
    input  logic        id_m1_use_i,
    input  logic [3:0]  id_m1_idx_i,

    // Control.
    input  logic        branch_i,        // taken branch/vector resolved in EX
    input  logic        ext_stall_i,     // extracode boundary busy
    input  logic        commit_flush_i,  // interrupt/fault/clear at MEM-WB

    // Forward selects: FWD_NONE / FWD_EX / FWD_WB.
    output logic [1:0]  fwd_a_o,
    output logic [1:0]  fwd_y_o,
    output logic [1:0]  fwd_r_o,
    output logic [1:0]  fwd_c_o,
    output logic [1:0]  fwd_m0_o,
    output logic [1:0]  fwd_m1_o,

    // Controller decisions.
    output logic        stall_id_o,
    output logic        stall_if_o,
    output logic        flush_if_id_o,
    output logic        flush_id_ex_o,
    output logic        flush_ex_wb_o
);
    localparam logic [1:0] FWD_NONE = 2'd0;
    localparam logic [1:0] FWD_EX   = 2'd1;
    localparam logic [1:0] FWD_WB   = 2'd2;

    // Raw destination matches, independent of readiness.  These drive the
    // stall decision so an unready EX producer is never silently bypassed.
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
    logic e1_a_hit;
    logic e1_y_hit;
    logic e1_r_hit;
    logic e1_c_hit;
    logic e1_m0_hit;
    logic e1_m1_hit;
    logic e1_any_hit;

    logic id_a_use;
    logic id_y_use;
    logic id_c_use;
    logic id_m0_use;
    logic id_m1_use;
    logic ex_ready;
    logic wb_ready;
    logic ex_a_ok;
    logic ex_y_ok;
    logic ex_r_ok;
    logic ex_m0_ok;
    logic ex_m1_ok;
    logic wb_need_stall;
    logic stall_use;

    // M-port comparison helper: M0 is constant zero, so index 0 never hits.
    function automatic logic m_hit(
        input logic       we,
        input logic [3:0] dst_idx,
        input logic       src_use,
        input logic [3:0] src_idx
    );
        m_hit = we && src_use && (dst_idx != 4'd0) && (src_idx != 4'd0) &&
                (dst_idx == src_idx);
    endfunction

    assign id_a_use  = id_valid_i && id_use_a_i;
    assign id_y_use  = id_valid_i && id_use_y_i;
    assign id_c_use  = id_valid_i && id_use_c_i;
    assign id_m0_use = id_valid_i && id_m0_use_i;
    assign id_m1_use = id_valid_i && id_m1_use_i;

    assign ex_a_hit = ex_valid_i && ex_we_a_i && id_a_use;
    assign ex_y_hit = ex_valid_i && ex_we_y_i && id_y_use;
    assign ex_r_hit = ex_valid_i && ex_we_r_i && id_valid_i && id_use_r_i;
    assign ex_c_hit = ex_valid_i && ex_we_c_i && id_c_use;
    assign ex_m0_hit = (m_hit(ex_we_m_i, ex_m_idx_i, id_m0_use, id_m0_idx_i) ||
                        m_hit(ex_we_m_b_i, ex_m_b_idx_i, id_m0_use,
                              id_m0_idx_i));
    assign ex_m1_hit = (m_hit(ex_we_m_i, ex_m_idx_i, id_m1_use, id_m1_idx_i) ||
                        m_hit(ex_we_m_b_i, ex_m_b_idx_i, id_m1_use,
                              id_m1_idx_i));

    assign wb_a_hit = wb_valid_i && wb_we_a_i && id_a_use;
    assign wb_y_hit = wb_valid_i && wb_we_y_i && id_y_use;
    assign wb_r_hit = wb_valid_i && wb_we_r_i && id_valid_i && id_use_r_i;
    assign wb_c_hit = wb_valid_i && wb_we_c_i && id_c_use;
    assign wb_m0_hit = (m_hit(wb_we_m_i, wb_m_idx_i, id_m0_use, id_m0_idx_i) ||
                        m_hit(wb_we_m_b_i, wb_m_b_idx_i, id_m0_use,
                              id_m0_idx_i));
    assign wb_m1_hit = (m_hit(wb_we_m_i, wb_m_idx_i, id_m1_use, id_m1_idx_i) ||
                        m_hit(wb_we_m_b_i, wb_m_b_idx_i, id_m1_use,
                              id_m1_idx_i));

    // EX1 hits.  The EX1 result is not registered yet, so it cannot be
    // forwarded.  Any match stalls ID for exactly one cycle (the instruction
    // then becomes the EX2 producer and forwards normally, unless it is
    // load-like).  A C writer is already covered by the EX1/EX2 C rule.
    assign e1_a_hit  = e1_valid_i && e1_we_a_i && id_a_use;
    assign e1_y_hit  = e1_valid_i && e1_we_y_i && id_y_use;
    assign e1_r_hit  = e1_valid_i && e1_we_r_i && id_valid_i && id_use_r_i;
    assign e1_c_hit  = e1_valid_i && e1_we_c_i && id_c_use;
    assign e1_m0_hit = (m_hit(e1_we_m_i, e1_m_idx_i, id_m0_use, id_m0_idx_i) ||
                        m_hit(e1_we_m_b_i, e1_m_b_idx_i, id_m0_use,
                              id_m0_idx_i));
    assign e1_m1_hit = (m_hit(e1_we_m_i, e1_m_idx_i, id_m1_use, id_m1_idx_i) ||
                        m_hit(e1_we_m_b_i, e1_m_b_idx_i, id_m1_use,
                              id_m1_idx_i));
    assign e1_any_hit = e1_a_hit || e1_y_hit || e1_r_hit || e1_c_hit ||
                        e1_m0_hit || e1_m1_hit;

    // EX results are usable only when EX is not a load-like producer.  C is
    // never EX-forwardable (see the module comment).
    assign ex_ready = ex_valid_i && !ex_is_load_i;
    assign wb_ready = wb_valid_i && wb_ready_i;

    assign ex_a_ok  = ex_a_hit  && ex_ready;
    assign ex_y_ok  = ex_y_hit  && ex_ready;
    assign ex_r_ok  = ex_r_hit  && ex_ready;
    assign ex_m0_ok = ex_m0_hit && ex_ready;
    assign ex_m1_ok = ex_m1_hit && ex_ready;

    assign fwd_a_o = !id_a_use ? FWD_NONE :
                     ex_a_hit ? (ex_ready ? FWD_EX : FWD_NONE) :
                     wb_a_hit ? (wb_ready ? FWD_WB : FWD_NONE) : FWD_NONE;
    assign fwd_y_o = !id_y_use ? FWD_NONE :
                     ex_y_hit ? (ex_ready ? FWD_EX : FWD_NONE) :
                     wb_y_hit ? (wb_ready ? FWD_WB : FWD_NONE) : FWD_NONE;
    assign fwd_r_o = !(id_valid_i && id_use_r_i) ? FWD_NONE :
                     ex_r_hit ? (ex_ready ? FWD_EX : FWD_NONE) :
                     wb_r_hit ? (wb_ready ? FWD_WB : FWD_NONE) : FWD_NONE;
    assign fwd_c_o = !id_c_use ? FWD_NONE :
                     ex_c_hit ? FWD_NONE :
                     wb_c_hit ? (wb_ready ? FWD_WB : FWD_NONE) : FWD_NONE;
    assign fwd_m0_o = !(id_m0_use && (id_m0_idx_i != 4'd0)) ? FWD_NONE :
                      ex_m0_hit ? (ex_ready ? FWD_EX : FWD_NONE) :
                      wb_m0_hit ? (wb_ready ? FWD_WB : FWD_NONE) : FWD_NONE;
    assign fwd_m1_o = !(id_m1_use && (id_m1_idx_i != 4'd0)) ? FWD_NONE :
                      ex_m1_hit ? (ex_ready ? FWD_EX : FWD_NONE) :
                      wb_m1_hit ? (wb_ready ? FWD_WB : FWD_NONE) : FWD_NONE;

    // Stall when ID needs a value that cannot be delivered yet:
    //   * EX1 producer: not registered yet -> always one bubble;
    //   * EX2 (the EX1/EX2 register) load-like producer for A/Y/R/M;
    //   * EX2 C writer (C is commit-time), regardless of load flag;
    //   * MEM-WB producer whose multi-cycle result is not final yet, unless a
    //     younger ready EX2 producer already supplies the same register.
    assign wb_need_stall = wb_valid_i && !wb_ready_i &&
                           ((wb_a_hit  && !ex_a_ok) ||
                            (wb_y_hit  && !ex_y_ok) ||
                            (wb_r_hit  && !ex_r_ok) ||
                            wb_c_hit ||
                            (wb_m0_hit && !ex_m0_ok) ||
                            (wb_m1_hit && !ex_m1_ok));

    assign stall_use = e1_any_hit ||
                       (ex_valid_i && id_valid_i &&
                        ((ex_is_load_i &&
                          (ex_a_hit || ex_y_hit || ex_r_hit ||
                           ex_m0_hit || ex_m1_hit)) ||
                         ex_c_hit)) ||
                       wb_need_stall;

    always_comb begin
        stall_id_o     = 1'b0;
        stall_if_o     = 1'b0;
        flush_if_id_o  = 1'b0;
        flush_id_ex_o  = 1'b0;
        flush_ex_wb_o  = 1'b0;

        if (commit_flush_i) begin
            flush_if_id_o = 1'b1;
            flush_id_ex_o = 1'b1;
            flush_ex_wb_o = 1'b1;
        end else if (branch_i) begin
            // Branch resolves in EX: the branch is in ID/EX and must reach
            // MEM-WB; only the younger IF/ID instruction is killed.
            flush_if_id_o = 1'b1;
        end else if (ext_stall_i) begin
            stall_id_o = 1'b1;
            stall_if_o = 1'b1;
        end else if (stall_use) begin
            stall_id_o = 1'b1;
            stall_if_o = 1'b1;
        end
    end

endmodule

`endif  // BESM6_PIPE_HAZARD_SV
