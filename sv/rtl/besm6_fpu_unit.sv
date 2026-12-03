// Retimed FPU execution unit for the four-stage pipeline core.
//
// This module is *not* used by the golden besm6_core.  It replaces the
// unconditional combinational `fpu_exec` call in besm6_core_pipe.sv.
//
// Structure:
//   * add/sub/mul/exponent/sign/shift/cyclic/YTA/RTE use a two-stage
//     registered fast path.  Stage 1 reproduces the fpu_add/fpu_multiply/
//     fpu_add_exponent/fpu_change_sign prologue and registers the exact
//     (exponent, mantissa, remainder, rounding flag) tuple handed to fpu_norm;
//     stage 2 runs the unchanged fpu_norm/round/overflow/SAT tail.  This is
//     still one outstanding operation; the only cost is one additional
//     result-ready cycle.
//   * DIV, PACK, UNPACK, COUNT and ANX run as explicit multi-cycle operations
//     with `busy_o`/`result_valid_o`.  The 40-iteration non-restoring divider
//     and the 48-iteration bit loops are evaluated one iteration per clock
//     instead of being unrolled into one long combinational path.
//
// The architectural result is bit-identical to the package-level `fpu_exec`:
// the same intermediate representation, the same early-stop divider, the same
// fpu_norm/round/overflow path and the same SAT/zero rules are used.  The
// fast path mirrors the non-slow branches of `fpu_exec`; the slow path
// reproduces `nr_div`, `fpu_pack`, `fpu_unpack`, `fpu_count_ones`,
// `fpu_highest_bit` and the `ANX` wrapper sequentially.
//
// Handshake:
//   * issue_valid_i / issue_ready_o: accept one operation when idle;
//   * result_valid_o is a held level: it rises when the result register is
//     valid and stays set until the consumer asserts ack_i (or clear_i);
//   * busy_o is high only while a slow operation is still iterating (the
//     fast path's second cycle is signalled by issue_ready_o going low, not
//     by busy_o).
//
// clear_i/reset cancel an unfinished operation without publishing a partial
// result.  The core asserts ack_i exactly when it commits or aborts the owning
// instruction, so a held result is never lost and never committed twice.
`ifndef BESM6_FPU_UNIT_SV
`define BESM6_FPU_UNIT_SV

`include "besm6_pkg.sv"

module besm6_fpu_unit (
    input  logic        clk,
    input  logic        rst,
    input  logic        clear_i = 1'b0,

    input  logic        issue_valid_i = 1'b0,
    output logic        issue_ready_o,
    input  logic [4:0]  op_i = 5'd31,
    input  logic [47:0] acc_i = 48'd0,
    input  logic [47:0] val_i = 48'd0,
    input  logic [47:0] prev_y_i = 48'd0,
    input  logic [5:0]  r_i = 6'd0,
    input  logic [14:0] imm_i = 15'd0,

    input  logic        ack_i = 1'b0,
    output logic        result_valid_o,
    output logic        busy_o,
    output logic [96:0] result_o
);
    import besm6_fpu_pkg::*;

    // The five operations moved off the unrolled combinational path.
    function automatic logic fpu_is_slow(input logic [4:0] op);
        fpu_is_slow = (op == FPU_DIV) || (op == FPU_PACK) ||
                      (op == FPU_UNPACK) || (op == FPU_COUNT) ||
                      (op == FPU_ANX);
    endfunction

    // Two-cycle fast path.  Stage 1 produces exactly the (exponent, mantissa,
    // remainder, rounding flag) tuple that the corresponding package function
    // would hand to fpu_norm, or a finished bypass word for the operations
    // that do not normalize.  Stage 2 runs the unchanged fpu_norm and applies
    // the YTA/SAT fixups.  Registering this tuple is equivalent to cutting
    // fpu_add/fpu_multiply immediately before their fpu_norm call; the
    // arithmetic below is a line-for-line copy of those prologues, so the
    // stage-2 result is bit-identical to the one-cycle fpu_exec path.
    typedef struct packed {
        logic               use_norm;
        logic               yta;
        logic [31:0]        ex;
        logic signed [63:0] man;
        logic [47:0]        y;
        logic               rflag;
        logic [5:0]         r;
        logic [47:0]        prev_y;
        logic [96:0]        bypass;
    } fpu_fast_pre_t;

    function automatic fpu_fast_pre_t fpu_fast_pre(
        input logic [4:0]  op,
        input logic [47:0] acc,
        input logic [47:0] val,
        input logic [5:0]  r,
        input logic [47:0] prev_y,
        input logic [14:0] imm
    );
        fpu_fast_pre_t s;
        logic signed [63:0] m1, m2, tm;
        logic signed [63:0] mm;
        logic [31:0] e1, e2, te, ee;
        int diff, d2, nbits, delta;
        logic [47:0] y, a0;
        logic [63:0] yy, a64;
        logic [95:0] sh;
        logic [127:0] p;
        logic rflag, neg;
        logic [6:0] src;
        begin
            s.use_norm = 1'b0;
            s.yta      = 1'b0;
            s.ex       = 32'd0;
            s.man      = 64'sd0;
            s.y        = 48'd0;
            s.rflag    = 1'b0;
            s.r        = r;
            s.prev_y   = prev_y;
            s.bypass   = {1'b0, prev_y, acc};

            case (op)
                FPU_ADD, FPU_SUB, FPU_REVSUB, FPU_AMX: begin
                    // fpu_add prologue up to (but excluding) fpu_norm.
                    m1 = me_man(acc);
                    e1 = me_exp(acc);
                    m2 = me_man(val);
                    e2 = me_exp(val);
                    if (!((op == FPU_REVSUB) || (op == FPU_AMX))) begin
                        if ((op == FPU_SUB) || (op == FPU_AMX))
                            m2 = -m2;
                    end else begin
                        if (!((op == FPU_SUB) || (op == FPU_AMX))) begin
                            m1 = -m1;
                        end else begin
                            if (m1[41])
                                m1 = -m1;
                            if (!m2[41])
                                m2 = -m2;
                        end
                    end
                    diff = 32'($signed({1'b0, e1}) - $signed({1'b0, e2}));
                    if (diff < 0) begin
                        diff = -diff;
                    end else begin
                        tm = m1; m1 = m2; m2 = tm;
                        te = e1; e1 = e2; e2 = te;
                    end
                    y = 48'd0;
                    rflag = 1'b0;
                    neg = m1[41];
                    if (diff == 0) begin
                        // No alignment or remainder.
                    end else if (diff <= 40) begin
                        yy = (m1 << (40 - diff)) & B40;
                        y = yy[47:0];
                        rflag = (y != 48'd0);
                        m1 = ((m1 >>> diff) |
                              (neg ? (-64'sd1 << (40 - diff)) : 64'sd0)) & B42;
                    end else if (diff <= 80) begin
                        d2 = diff - 40;
                        rflag = (m1 != 0);
                        yy = ((m1 >>> d2) |
                              (neg ? (-64'sd1 << (40 - d2)) : 64'sd0)) & B40;
                        y = yy[47:0];
                        m1 = neg ? $signed(B42) : 64'sd0;
                    end else begin
                        rflag = (m1 != 0);
                        if (neg) begin
                            y = 48'hFFFFFFFFFF;
                            m1 = $signed(B42);
                        end else begin
                            y = 48'd0;
                            m1 = 64'sd0;
                        end
                    end
                    m1 = m1 + m2;
                    if (m1[40] ^ m1[41]) begin
                        rflag = rflag | m1[0];
                        y = (y >> 1) | (m1[0] ? 48'h8000000000 : 48'd0);
                        m1 = m1 >>> 1;
                        e2 = e2 + 32'd1;
                    end
                    s.use_norm = 1'b1;
                    s.ex       = e2;
                    s.man      = m1;
                    s.y        = y;
                    s.rflag    = rflag;
                end
                FPU_MUL: begin
                    // fpu_multiply prologue up to (but excluding) fpu_norm.
                    if ((acc == 48'd0) || (val == 48'd0)) begin
                        s.bypass = fpu_zero(prev_y);
                    end else begin
                        m1 = me_man(acc);
                        m2 = me_man(val);
                        ee = me_exp(acc) + me_exp(val) - 32'd64;
                        p = me_multiply(m1, m2);
                        m1 = p[127:64];
                        yy = p[63:0];
                        if (m1[40] ^ m1[41]) begin
                            m1 = m1 >>> 1;
                            ee = ee + 32'd1;
                        end
                        s.use_norm = 1'b1;
                        s.ex       = ee;
                        s.man      = m1;
                        s.y        = yy[47:0];
                        s.rflag    = (yy != 64'd0);
                    end
                end
                FPU_EXP_MEM_ADD, FPU_EXP_MEM_SUB,
                FPU_EXP_IMM_ADD, FPU_EXP_IMM_SUB: begin
                    src = (op == FPU_EXP_MEM_ADD || op == FPU_EXP_MEM_SUB)
                          ? val[47:41] : imm[6:0];
                    delta = (op == FPU_EXP_MEM_ADD || op == FPU_EXP_IMM_ADD)
                            ? ($signed({25'd0, src}) - 64)
                            : (64 - $signed({25'd0, src}));
                    s.use_norm = 1'b1;
                    s.ex       = me_exp(acc) + delta[31:0];
                    s.man      = me_man(acc);
                    s.y        = 48'd0;
                    s.rflag    = 1'b0;
                end
                FPU_CHSIGN: begin
                    mm = me_man(acc);
                    ee = me_exp(acc);
                    if (val[40]) begin
                        mm = -mm;
                        if (mm[40] ^ mm[41]) begin
                            mm = mm >>> 1;
                            ee = ee + 32'd1;
                        end
                    end
                    s.use_norm = 1'b1;
                    s.ex       = ee;
                    s.man      = mm;
                    s.y        = 48'd0;
                    s.rflag    = 1'b0;
                end
                FPU_SHIFT_MEM, FPU_SHIFT_IMM: begin
                    nbits = (op == FPU_SHIFT_MEM)
                            ? ($signed({25'd0, val[47:41]}) - 64)
                            : ($signed({25'd0, imm[6:0]}) - 64);
                    sh = fpu_shift(acc, prev_y, nbits);
                    s.bypass = {1'b0, sh[47:0], sh[95:48]};
                end
                FPU_CYCLIC: s.bypass = {1'b0, 48'd0,
                                        fpu_cyclic_add(acc, val)};
                FPU_YTA: begin
                    if ((r & R_LOG) != 6'd0) begin
                        s.bypass = {1'b0, prev_y, prev_y};
                    end else begin
                        a0 = (acc & 48'hFE0000000000) |
                             (prev_y & 48'hFFFFFFFFFF);
                        delta = $signed({25'd0, imm[6:0]}) - 64;
                        s.use_norm = 1'b1;
                        s.yta      = 1'b1;
                        s.ex       = me_exp(a0) + delta[31:0];
                        s.man      = me_man(a0);
                        s.y        = 48'd0;
                        s.rflag    = 1'b0;
                    end
                end
                FPU_RTE: begin
                    a64 = ({57'd0, ({1'b0, r} & imm[6:0])} << 41) & M48;
                    s.bypass = {1'b0, prev_y, a64[47:0]};
                end
                default: s.bypass = {1'b0, prev_y, acc};
            endcase
            fpu_fast_pre = s;
        end
    endfunction

    function automatic logic [96:0] fpu_fast_finish(
        input fpu_fast_pre_t s
    );
        logic [96:0] res;
        begin
            res = s.use_norm
                  ? fpu_norm(s.ex, s.man, s.y, s.rflag, s.r, s.prev_y)
                  : s.bypass;
            if (s.yta)
                res[95:48] = s.prev_y;
            if (res[96])
                res[47:0] = SAT;
            fpu_fast_finish = res;
        end
    endfunction

    // ------------------------------------------------------------------
    // Sequential state.
    // ------------------------------------------------------------------
    logic        busy_q;
    logic        done_q;
    // Fast-path stage-2 valid: stage 1 was captured on the issue edge and its
    // normalize/round/pack result lands in result_q one cycle later.
    logic        fast_pend_q;
    fpu_fast_pre_t fast_pre_q;

    logic [4:0]  op_q;
    logic [47:0] acc_q;
    logic [47:0] val_q;
    logic [47:0] prev_y_q;
    logic [5:0]  r_q;
    logic [5:0]  step_q;

    // PACK / UNPACK / COUNT / ANX scratch.
    logic [47:0] res48_q;
    logic [47:0] v_q;
    logic [47:0] m64_q;
    logic [5:0]  cnt_q;
    logic        found_q;
    logic [5:0]  hb_q;

    // DIV scratch (same names/roles as nr_div).
    logic signed [63:0] rem_q;
    logic signed [63:0] div_q;
    logic signed [63:0] quot_q;
    logic [31:0] qe_q;
    logic [39:0] bitmask_q;
    logic        stop_q;

    logic [96:0] result_q;

    // ------------------------------------------------------------------
    // Combinational initial values and final result.
    // ------------------------------------------------------------------
    logic signed [63:0] div_n_init;
    logic signed [63:0] div_d_init;
    logic [31:0] div_ne_init;
    logic        div_short;

    logic signed [63:0] div_n;
    logic signed [63:0] div_d;
    logic [31:0] div_ne;
    logic [31:0] div_qe;
    logic signed [63:0] div_rem;
    logic signed [63:0] div_div;
    logic [63:0] div_bitmask;

    always_comb begin
        div_n_init  = me_man(acc_i);
        div_d_init  = me_man(val_i);
        div_ne_init = me_exp(acc_i);
        div_n       = div_n_init;
        div_d       = div_d_init;
        div_ne      = div_ne_init;
        div_qe      = 32'd0;
        div_rem     = 64'sd0;
        div_div     = 64'sd0;
        div_bitmask = 64'd0;
        div_short   = 1'b0;

        if (div_d == $signed(BIT40)) begin
            // nr_div's exact-divisor shortcut.
            div_short = 1'b1;
            div_qe    = div_ne - me_exp(val_i) + 32'd64 + 32'd1;
            div_rem   = div_n;
        end else begin
            div_n = div_n << 1;
            div_d = div_d << 1;
            if (abs64(div_n) >= abs64(div_d)) begin
                div_n  = div_n >>> 1;
                div_ne = div_ne + 32'd1;
            end
            div_qe      = div_ne - me_exp(val_i) + 32'd64;
            div_rem     = div_n;
            div_div     = div_d;
            div_bitmask = BIT40;
        end
    end

    logic [63:0] div_tmp;
    assign div_tmp = rem_q + BIT40 - 64'd1;

    logic [96:0] slow_final;
    logic [63:0] div_zero_test;
    logic [95:0] anx_shift;
    logic [5:0]  anx_hb;
    int          anx_nbits;

    always_comb begin
        slow_final    = {1'b0, prev_y_q, 48'd0};
        div_zero_test = {16'd0, val_q} ^ ({16'd0, val_q} << 1);
        anx_shift     = 96'd0;
        anx_hb        = 6'd48;
        anx_nbits     = 0;

        case (op_q)
            FPU_PACK: begin
                slow_final = {1'b0, 48'd0, res48_q};
            end
            FPU_UNPACK: begin
                slow_final = {1'b0, 48'd0, res48_q};
            end
            FPU_COUNT: begin
                slow_final = {1'b0, 48'd0,
                              fpu_cyclic_add({42'd0, cnt_q}, val_q)};
            end
            FPU_ANX: begin
                if (acc_q != 48'd0) begin
                    anx_hb    = found_q ? (6'd48 - hb_q) : 6'd48;
                    anx_nbits = 48 - int'(anx_hb);
                    anx_shift = fpu_shift(acc_q, prev_y_q, anx_nbits);
                    slow_final = {1'b0, anx_shift[47:0],
                                  fpu_cyclic_add({42'd0, anx_hb}, val_q)};
                end else begin
                    slow_final = {1'b0, 48'd0,
                                  fpu_cyclic_add(48'd0, val_q)};
                end
            end
            FPU_DIV: begin
                if ((div_zero_test & BIT41) == 64'd0) begin
                    slow_final = {1'b0, 48'd0, 48'd0};
                end else begin
                    slow_final = fpu_norm(qe_q, quot_q, 48'd0, 1'b0,
                                          r_q, prev_y_q);
                end
            end
            default: begin
                slow_final = {1'b0, prev_y_q, 48'd0};
            end
        endcase

        if (slow_final[96])
            slow_final[47:0] = SAT;
    end

    logic [96:0] fast_res;
    fpu_fast_pre_t fast_pre_c;
    assign fast_pre_c = fpu_fast_pre(op_i, acc_i, val_i, r_i, prev_y_i, imm_i);
    assign fast_res   = fpu_fast_finish(fast_pre_q);

    assign issue_ready_o  = !busy_q && !done_q && !fast_pend_q;
    assign result_valid_o = done_q;
    assign busy_o         = busy_q;
    assign result_o       = result_q;

    // ------------------------------------------------------------------
    // One operation at a time.  The fast path is two cycles: the issue edge
    // captures the stage-1 tuple, the next edge captures the stage-2 result
    // and raises result_valid_o.  fast_pend_q holds issue_ready_o low so a
    // second operation cannot overwrite stage 1.  busy_o stays low here; the
    // core waits on result_valid_o/fpu_pending for the fast-path latency.
    // ------------------------------------------------------------------
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            busy_q    <= 1'b0;
            done_q    <= 1'b0;
            fast_pend_q <= 1'b0;
            fast_pre_q <= '0;
            op_q      <= FPU_NONE;
            acc_q     <= 48'd0;
            val_q     <= 48'd0;
            prev_y_q  <= 48'd0;
            r_q       <= 6'd0;
            step_q    <= 6'd0;
            res48_q   <= 48'd0;
            v_q       <= 48'd0;
            m64_q     <= 48'd0;
            cnt_q     <= 6'd0;
            found_q   <= 1'b0;
            hb_q      <= 6'd0;
            rem_q     <= 64'sd0;
            div_q     <= 64'sd0;
            quot_q    <= 64'sd0;
            qe_q      <= 32'd0;
            bitmask_q <= 40'd0;
            stop_q    <= 1'b0;
            result_q  <= {1'b0, 48'd0, 48'd0};
        end else if (clear_i) begin
            busy_q      <= 1'b0;
            done_q      <= 1'b0;
            fast_pend_q <= 1'b0;
        end else if (ack_i) begin
            busy_q      <= 1'b0;
            done_q      <= 1'b0;
            fast_pend_q <= 1'b0;
        end else if (busy_q) begin
            case (op_q)
                FPU_DIV: begin
                    if (step_q < 6'd40) begin
                        if (!stop_q) begin
                            if (rem_q == 64'sd0) begin
                                stop_q <= 1'b1;
                            end else begin
                                if (div_tmp < (64'd2 * BIT40 - 64'd1)) begin
                                    rem_q <= rem_q * 2;
                                end else if ($signed(rem_q ^ div_q) >= 0) begin
                                    quot_q <= quot_q + bitmask_q;
                                    rem_q  <= rem_q * 2 - div_q;
                                end else begin
                                    quot_q <= quot_q - bitmask_q;
                                    rem_q  <= rem_q * 2 + div_q;
                                end
                                bitmask_q <= bitmask_q >> 1;
                            end
                        end
                        step_q <= step_q + 6'd1;
                    end else begin
                        result_q <= slow_final;
                        done_q   <= 1'b1;
                        busy_q   <= 1'b0;
                    end
                end
                FPU_PACK: begin
                    if (step_q < 6'd48) begin
                        if (val_q[step_q[5:0]]) begin
                            res48_q <= res48_q >> 1;
                            if (acc_q[step_q[5:0]])
                                res48_q[47] <= 1'b1;
                        end
                        step_q <= step_q + 6'd1;
                    end else begin
                        result_q <= slow_final;
                        done_q   <= 1'b1;
                        busy_q   <= 1'b0;
                    end
                end
                FPU_UNPACK: begin
                    if (step_q < 6'd48) begin
                        res48_q <= res48_q << 1;
                        if (m64_q[47]) begin
                            if (v_q[47])
                                res48_q[0] <= 1'b1;
                            v_q <= v_q << 1;
                        end
                        m64_q  <= m64_q << 1;
                        step_q <= step_q + 6'd1;
                    end else begin
                        result_q <= slow_final;
                        done_q   <= 1'b1;
                        busy_q   <= 1'b0;
                    end
                end
                FPU_COUNT: begin
                    if (step_q < 6'd48) begin
                        if (acc_q[step_q[5:0]])
                            cnt_q <= cnt_q + 6'd1;
                        step_q <= step_q + 6'd1;
                    end else begin
                        result_q <= slow_final;
                        done_q   <= 1'b1;
                        busy_q   <= 1'b0;
                    end
                end
                FPU_ANX: begin
                    if (step_q < 6'd48) begin
                        if (acc_q[47 - step_q[5:0]] && !found_q) begin
                            found_q <= 1'b1;
                            hb_q    <= 47 - step_q[5:0];
                        end
                        step_q <= step_q + 6'd1;
                    end else begin
                        result_q <= slow_final;
                        done_q   <= 1'b1;
                        busy_q   <= 1'b0;
                    end
                end
                default: begin
                    // Defensive: only slow ops enter busy_q.
                    result_q <= slow_final;
                    done_q   <= 1'b1;
                    busy_q   <= 1'b0;
                end
            endcase
        end else if (fast_pend_q) begin
            // Stage 2 completes: normalize/round/pack the registered tuple.
            result_q    <= fast_res;
            done_q      <= 1'b1;
            fast_pend_q <= 1'b0;
            busy_q      <= 1'b0;
        end else if (issue_valid_i) begin
            op_q      <= op_i;
            acc_q     <= acc_i;
            val_q     <= val_i;
            prev_y_q  <= prev_y_i;
            r_q       <= r_i;
            step_q    <= 6'd0;
            res48_q   <= 48'd0;
            v_q       <= acc_i;
            m64_q     <= val_i;
            cnt_q     <= 6'd0;
            found_q   <= 1'b0;
            hb_q      <= 6'd0;
            qe_q      <= div_qe;
            quot_q    <= div_short ? div_rem : 64'sd0;
            rem_q     <= div_rem;
            div_q     <= div_div;
            bitmask_q <= div_bitmask[39:0];
            stop_q    <= 1'b0;

            if (fpu_is_slow(op_i)) begin
                busy_q      <= 1'b1;
                done_q      <= 1'b0;
                fast_pend_q <= 1'b0;
                // Exact-divisor DIV is already finished: finalize next cycle.
                if ((op_i == FPU_DIV) && div_short)
                    step_q <= 6'd40;
            end else begin
                // Capture stage 1; stage 2 lands next cycle.
                fast_pre_q  <= fast_pre_c;
                fast_pend_q <= 1'b1;
                busy_q      <= 1'b0;
                done_q      <= 1'b0;
            end
        end
    end

endmodule

`endif  // BESM6_FPU_UNIT_SV
