// Retimed FPU execution unit for the four-stage pipeline core.
//
// This module is *not* used by the golden besm6_core.  It replaces the
// unconditional combinational `fpu_exec` call in besm6_core_pipe.sv.
//
// Structure:
//   * add/sub/exponent/sign/shift/cyclic/YTA/RTE use a three-stage
//     registered fast path.  Stage 1 registers the operands and (for the add
//     family) the negated/swapped/aligned operands; stage 2 reproduces the
//     fpu_add/fpu_add_exponent/fpu_change_sign prologue and registers the
//     exact (exponent, mantissa, remainder, rounding flag) tuple handed to
//     fpu_norm; stage 3 runs the unchanged fpu_norm/round/overflow/SAT tail.
//   * MUL uses one extra stage on top of that path.  Stage 1 registers the
//     absolute-value magnitudes |me_man(acc)| and |me_man(val)| plus the
//     product sign; stage 2 computes the raw magnitude partial products
//     {hi, lo}; stage 3 reproduces the fpu_multiply prologue; stage 4 runs
//     fpu_norm.  The abs/negate carry chain and the multiplier array are
//     therefore in different cycles, and neither is in the issue cycle.
//     This costs one extra result-ready cycle for MUL only (fast latency
//     2 -> 3, counted from the issue edge; the TB pins it).
//     This is still one outstanding operation; for the other fast ops the
//     cost remains one additional result-ready cycle over fpu_exec.
//   * DIV, PACK, UNPACK, COUNT and ANX run as explicit multi-cycle operations
//     with `busy_o`/`result_valid_o`.  The 40-iteration non-restoring divider
//     runs one iteration per clock (DIV_STEPS_PER_CYCLE; same `stop`/2^39
//     shortcut); PACK/UNPACK consume 8 bits per clock; COUNT and ANX are
//     fully parallel popcount / leading-one operators.  The grouped helpers
//     below replay the package loops bit-for-bit, so the architectural result
//     is unchanged while the slow-op latency drops from 42/50 cycles.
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

`include "common/besm6_pkg.sv"

// Exact replacement for besm6_fpu_pkg::me_multiply.
//
// The FPU multiplier is the single largest combinational cone in the core.
// The default build keeps the original two-product `man*a + man*b`
// implementation (bit-identical, and the simulation/equivalence path).
// Defining BESM6_GOWIN_DSP builds the same 41x41 magnitude product from an
// array of GW5A MULT12X12 hard multipliers instead:
//
//   mag_a = |me_man(acc)|, mag_b = |me_man(val)|
//   P     = mag_a * mag_b                       (82-bit unsigned product)
//   man   = P >> 40,  mr = P & (2^40-1)
//   then the identical sign-completion tail from me_multiply.
//
// MULT12X12 is a purely combinational A*B primitive when its register
// parameters are left at BYPASS.  Yosys' `synth_gowin -family gw5a` does not
// infer DSP from a behavioral `*` (the mul2dsp/dsp_map path runs only for
// gw1n/gw2a), so this module is instantiated explicitly.
module besm6_fpu_mul (
    input  logic [47:0]  acc,
    input  logic [47:0]  val,
    output logic [127:0] p
);
    import besm6_fpu_pkg::*;

    logic signed [63:0] man_in, x_in;

    assign man_in = me_man(acc);
    assign x_in   = me_man(val);

`ifdef BESM6_GOWIN_DSP
    logic signed [63:0] am, ax;
    logic        [40:0] a, b;
    logic               neg;

    assign am  = man_in[63] ? -man_in : man_in;
    assign ax  = x_in[63]   ? -x_in   : x_in;
    assign a   = am[40:0];
    assign b   = ax[40:0];
    assign neg = man_in[63] ^ x_in[63];

    // Full 12x12 cross terms map to nine MULT12X12 blocks.
    logic [23:0] q00, q01, q10, q02, q11, q20, q12, q21, q22;
    // The 5-bit top chunks are cheaper in LUTs.
    logic [16:0] q03, q30, q13, q31, q23, q32;
    logic [9:0]  q33;

    MULT12X12 u00(.DOUT(q00), .A(a[11:0]),  .B(b[11:0]),  .CLK(1'b0), .CE(1'b1), .RESET(1'b0));
    MULT12X12 u01(.DOUT(q01), .A(a[11:0]),  .B(b[23:12]), .CLK(1'b0), .CE(1'b1), .RESET(1'b0));
    MULT12X12 u10(.DOUT(q10), .A(a[23:12]), .B(b[11:0]),  .CLK(1'b0), .CE(1'b1), .RESET(1'b0));
    MULT12X12 u02(.DOUT(q02), .A(a[11:0]),  .B(b[35:24]), .CLK(1'b0), .CE(1'b1), .RESET(1'b0));
    MULT12X12 u11(.DOUT(q11), .A(a[23:12]), .B(b[23:12]), .CLK(1'b0), .CE(1'b1), .RESET(1'b0));
    MULT12X12 u20(.DOUT(q20), .A(a[35:24]), .B(b[11:0]),  .CLK(1'b0), .CE(1'b1), .RESET(1'b0));
    MULT12X12 u12(.DOUT(q12), .A(a[23:12]), .B(b[35:24]), .CLK(1'b0), .CE(1'b1), .RESET(1'b0));
    MULT12X12 u21(.DOUT(q21), .A(a[35:24]), .B(b[23:12]), .CLK(1'b0), .CE(1'b1), .RESET(1'b0));
    MULT12X12 u22(.DOUT(q22), .A(a[35:24]), .B(b[35:24]), .CLK(1'b0), .CE(1'b1), .RESET(1'b0));

    assign q03 = a[11:0]  * b[40:36];
    assign q30 = a[40:36] * b[11:0];
    assign q13 = a[23:12] * b[40:36];
    assign q31 = a[40:36] * b[23:12];
    assign q23 = a[35:24] * b[40:36];
    assign q32 = a[40:36] * b[35:24];
    assign q33 = a[40:36] * b[40:36];

    logic [25:0] s1, s2, s3, s4;
    logic [17:0] s5;

    assign s1 = {1'b0, q01} + {1'b0, q10};
    assign s2 = {2'b0, q02} + {2'b0, q11} + {2'b0, q20};
    assign s3 = {2'b0, q12} + {2'b0, q21} + {9'd0, q03} + {9'd0, q30};
    assign s4 = {2'b0, q22} + {9'd0, q13} + {9'd0, q31};
    assign s5 = {1'b0, q23} + {1'b0, q32};

    logic [81:0] prod;
    assign prod = {58'd0, q00}
                + ({57'd0, s1} << 12)
                + ({56'd0, s2} << 24)
                + ({56'd0, s3} << 36)
                + ({56'd0, s4} << 48)
                + ({64'd0, s5} << 60)
                + ({72'd0, q33} << 72);

    logic signed [63:0] man, mr;

    always_comb begin
        man = prod >> 40;
        mr  = prod & B40;
        if (neg) begin
            man = ~man;
            mr  = mr ^ B40;
            mr  = mr + 64'd1;
            man = man + (mr >> 40);
            mr  = mr & B40;
        end
        p = {man, mr};
    end
`else
    assign p = me_multiply(man_in, x_in);
`endif
endmodule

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

    // ------------------------------------------------------------------
    // Exact grouped replicas of the package slow-path loops.
    //
    // The architecture is defined by the bit-serial loops in
    // besm6_fpu_pkg / fpu_exec.  The helpers below evaluate several loop
    // iterations per clock but keep the exact per-iteration data flow, so
    // the result is bit-identical to the package oracle:
    //
    //   * DIV: the non-restoring `nr_div` step is applied
    //     DIV_STEPS_PER_CYCLE times per clock with the same early `stop`
    //     and 2^39 shortcut.  Only exponent/quotient are architecturally
    //     visible, so the extra zero-weight steps used when 40 is not a
    //     multiple of the group size cannot change the result.
    //
    //     DIV_STEPS_PER_CYCLE is a timing knob, not an architectural one.
    //     Two steps per clock put two serial 64-bit remainder add/sub carry
    //     chains in one cycle (~134 cells in the GW5AST OOC netlist, the
    //     longest core path).  One step per clock halves that cone; the only
    //     cost is divider latency (40 grouped iterations instead of 20) and
    //     no ISA-visible result changes.
    //   * PACK / UNPACK: the 48-bit conditional-shift loops are applied in
    //     six 8-bit groups (ascending for PACK, descending for UNPACK),
    //     preserving the original mask/val consumption order.  One shared
    //     group datapath per operation keeps the area near the bit-serial
    //     baseline.
    //   * COUNT / ANX: parallel popcount / leading-one encoder replaces the
    //     48-iteration loops.
    // ------------------------------------------------------------------
    // One step per clock: the 64-bit remainder add/sub is on the core's
    // critical path, so a second serial step cannot close 66.67 MHz.  The
    // 40-bit quotient still completes in DIV_ITERATIONS clocks.
    localparam int DIV_STEPS_PER_CYCLE = 1;
`ifdef BESM6_GOWIN_DSP
    // Gowin area build: the divider remainder/quotient are provably bounded
    // by +/-3*2^41, so 45 bits are sufficient (the package oracle uses 64).
    localparam int DIV_W = 45;
`else
    localparam int DIV_W = 64;
`endif
    localparam int DIV_ITERATIONS =
        (40 + DIV_STEPS_PER_CYCLE - 1) / DIV_STEPS_PER_CYCLE;
    localparam logic [5:0] DIV_ITERATIONS_Q = DIV_ITERATIONS;
    localparam logic [5:0] PACK_GROUPS = 6'd6;

    typedef struct packed {
        logic signed [DIV_W-1:0] rem;
        logic signed [DIV_W-1:0] quot;
        logic [39:0]        bitmask;
        logic               stop;
    } div_state_t;

    typedef struct packed {
        logic [47:0] res;
        logic [47:0] v;
    } unpack_state_t;

    // One `nr_div` loop body.  This is a literal copy of the body in
    // besm6_fpu_pkg::nr_div (same range test, same signed xor sign test,
    // same quotient/remainder updates).
    function automatic div_state_t fpu_div_one_step(
        input div_state_t s,
        input logic signed [DIV_W-1:0] d
    );
        div_state_t n;
        begin
            n = s;
            if (!n.stop) begin
                if (n.rem == 64'sd0) begin
                    n.stop = 1'b1;
                end else begin
                    // nr_div's range test is
                    //     unsigned(rem + 2^39 - 1) < 2^40 - 1,
                    // which is exactly -(2^39-1) <= rem <= 2^39-1.  Coding it
                    // as a bit test removes a full DIV_W-bit add/compare carry
                    // chain from the divide step (measured Gowin OOC chain
                    // 134 -> 117 cells) without changing the predicate for any
                    // 2's-complement rem; see tests/test_besm6_fpu_unit.py.
                    if ((n.rem[DIV_W-1:39] == '0) ||
                        ((&n.rem[DIV_W-1:39]) && (|n.rem[38:0]))) begin
                        n.rem = n.rem * 2;
                    end else if ($signed(n.rem ^ d) >= 0) begin
                        n.quot = n.quot + n.bitmask;
                        n.rem  = n.rem * 2 - d;
                    end else begin
                        n.quot = n.quot - n.bitmask;
                        n.rem  = n.rem * 2 + d;
                    end
                    n.bitmask = n.bitmask >> 1;
                end
            end
            fpu_div_one_step = n;
        end
    endfunction

    function automatic div_state_t fpu_div_group_step(
        input div_state_t s,
        input logic signed [DIV_W-1:0] d
    );
        div_state_t n;
        begin
            n = s;
            for (int i = 0; i < DIV_STEPS_PER_CYCLE; i = i + 1)
                n = fpu_div_one_step(n, d);
            fpu_div_group_step = n;
        end
    endfunction

    // PACK loop, 8 ascending iterations.  mask bit selects; data bit is
    // inserted at bit 47 after the conditional right shift.
    function automatic logic [47:0] fpu_pack_group8(
        input logic [47:0] res,
        input logic [7:0] data,
        input logic [7:0] mask
    );
        logic [47:0] t;
        begin
            t = res;
            for (int j = 0; j < 8; j = j + 1) begin
                if (mask[j]) begin
                    t = t >> 1;
                    t[47] = data[j];
                end
            end
            fpu_pack_group8 = t;
        end
    endfunction

    // UNPACK loop, 8 descending iterations (mask MSB first).  Result shifts
    // every bit; a set mask bit consumes the current top bit of v.
    function automatic unpack_state_t fpu_unpack_group8(
        input logic [47:0] res,
        input logic [47:0] v,
        input logic [7:0] mask
    );
        unpack_state_t s;
        begin
            s.res = res;
            s.v = v;
            for (int j = 0; j < 8; j = j + 1) begin
                s.res = s.res << 1;
                if (mask[7 - j]) begin
                    s.res[0] = s.v[47];
                    s.v = s.v << 1;
                end
            end
            fpu_unpack_group8 = s;
        end
    endfunction

    // Popcount of one byte with a small balanced adder tree.
    function automatic logic [3:0] fpu_pop8(input logic [7:0] w);
        logic [1:0] a, b, c, d;
        logic [2:0] e, f;
        begin
            a = {1'b0, w[0]} + {1'b0, w[1]};
            b = {1'b0, w[2]} + {1'b0, w[3]};
            c = {1'b0, w[4]} + {1'b0, w[5]};
            d = {1'b0, w[6]} + {1'b0, w[7]};
            e = a + b;
            f = c + d;
            fpu_pop8 = e + f;
        end
    endfunction

    function automatic logic [5:0] fpu_popcount48(input logic [47:0] w);
        logic [3:0] p0, p1, p2, p3, p4, p5;
        logic [4:0] q0, q1, q2;
        logic [5:0] r0;
        begin
            p0 = fpu_pop8(w[7:0]);
            p1 = fpu_pop8(w[15:8]);
            p2 = fpu_pop8(w[23:16]);
            p3 = fpu_pop8(w[31:24]);
            p4 = fpu_pop8(w[39:32]);
            p5 = fpu_pop8(w[47:40]);
            q0 = p0 + p1;
            q1 = p2 + p3;
            q2 = p4 + p5;
            r0 = q0 + q1;
            fpu_popcount48 = r0 + q2;
        end
    endfunction

    // Highest set-bit index (0 = LSB), or 48 for zero.  Six 8-bit
    // priority encoders selected high-to-low; shorter than a 48-deep chain.
    function automatic logic [3:0] fpu_msb8(input logic [7:0] w);
        begin
            if (w[7]) fpu_msb8 = 4'd7;
            else if (w[6]) fpu_msb8 = 4'd6;
            else if (w[5]) fpu_msb8 = 4'd5;
            else if (w[4]) fpu_msb8 = 4'd4;
            else if (w[3]) fpu_msb8 = 4'd3;
            else if (w[2]) fpu_msb8 = 4'd2;
            else if (w[1]) fpu_msb8 = 4'd1;
            else if (w[0]) fpu_msb8 = 4'd0;
            else fpu_msb8 = 4'd8;
        end
    endfunction

    function automatic logic [5:0] fpu_msb48(input logic [47:0] w);
        logic [3:0] h5, h4, h3, h2, h1, h0;
        begin
            h5 = fpu_msb8(w[47:40]);
            h4 = fpu_msb8(w[39:32]);
            h3 = fpu_msb8(w[31:24]);
            h2 = fpu_msb8(w[23:16]);
            h1 = fpu_msb8(w[15:8]);
            h0 = fpu_msb8(w[7:0]);
            if (h5 != 4'd8)      fpu_msb48 = 6'd40 + h5;
            else if (h4 != 4'd8) fpu_msb48 = 6'd32 + h4;
            else if (h3 != 4'd8) fpu_msb48 = 6'd24 + h3;
            else if (h2 != 4'd8) fpu_msb48 = 6'd16 + h2;
            else if (h1 != 4'd8) fpu_msb48 = 6'd8 + h1;
            else if (h0 != 4'd8) fpu_msb48 = h0;
            else                 fpu_msb48 = 6'd48;
        end
    endfunction

    // Three-cycle fast path.  Stage 1 registers the operands and the raw
    // magnitude partial products; stage 2 produces exactly the (exponent,
    // mantissa, remainder, rounding flag) tuple that the corresponding package
    // function would hand to fpu_norm, or a finished bypass word for the
    // operations that do not normalize.  Stage 3 runs the unchanged fpu_norm
    // and applies the YTA/SAT fixups.  Registering this tuple is equivalent to
    // cutting fpu_add/fpu_multiply immediately before their fpu_norm call; the
    // arithmetic below is a line-for-line copy of those prologues, so the
    // stage-3 result is bit-identical to the one-cycle fpu_exec path.  The
    // ADD family is split at its long carry boundary: fpu_add_align (issue)
    // computes the negated/swapped/aligned operands, and the stage-2 add
    // finish below computes `m1 + m2` plus the post-shift.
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

    // Intermediate image of the ADD/SUB/REVSUB/AMX prologue after operand
    // negation, exponent comparison, swap and alignment, but *before* the
    // 41-bit mantissa add.  Registering this at the issue edge (instead of the
    // raw operands) splits the two long carry chains of the old prologue:
    // the issue cone contains the negate + swap/align muxes, stage 2 contains
    // a single 41-bit add + post-shift.  The external fast-path latency is
    // unchanged (three cycles); only the register boundary moves.
    typedef struct packed {
        logic signed [63:0] m1;
        logic signed [63:0] m2;
        logic [31:0]        ex;
        logic [47:0]        y;
        logic               rflag;
    } fpu_add_align_t;

    function automatic fpu_fast_pre_t fpu_fast_pre(
        input logic [4:0]  op,
        input logic [47:0] acc,
        input logic [47:0] val,
        input logic [5:0]  r,
        input logic [47:0] prev_y,
        input logic [14:0] imm,
        input logic [127:0] mul_p
    );
        fpu_fast_pre_t s;
        logic signed [63:0] m1;
        logic signed [63:0] mm;
        logic [63:0] yy;
        logic [31:0] ee;
        int nbits, delta;
        logic [47:0] a0;
        logic [63:0] a64;
        logic [95:0] sh;
        logic [127:0] p;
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
                FPU_MUL: begin
                    // fpu_multiply prologue up to (but excluding) fpu_norm.
                    if ((acc == 48'd0) || (val == 48'd0)) begin
                        s.bypass = fpu_zero(prev_y);
                    end else begin
                        ee = me_exp(acc) + me_exp(val) - 32'd64;
                        p = mul_p;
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
    // MUL product stage valid: the magnitudes were captured on the issue edge
    // and mul_pre_q is computed in this cycle; the prologue/norm stages follow.
    logic        fast_mulp_q;
    fpu_fast_pre_t fast_pre_q;

    logic [4:0]  op_q;
    logic [47:0] acc_q;
    logic [47:0] val_q;
    logic [47:0] prev_y_q;
    logic [5:0]  r_q;
    logic [5:0]  step_q;

    // PACK / UNPACK scratch.
    logic [47:0] res48_q;
    logic [47:0] v_q;

    // DIV scratch (same names/roles as nr_div).
    logic signed [DIV_W-1:0] rem_q;
    logic signed [DIV_W-1:0] div_q;
    logic signed [DIV_W-1:0] quot_q;
    logic [31:0] qe_q;
    logic [39:0] bitmask_q;
    logic        stop_q;

    logic [96:0] result_q;

    // ------------------------------------------------------------------
    // Combinational initial values and final result.
    // ------------------------------------------------------------------
    // DIV initialization is split over the two cycles after issue.  The
    // first busy cycle computes and registers the operand magnitudes and the
    // exact-divisor test; the second cycle compares the registered
    // magnitudes, forms the quotient exponent, and loads the initial
    // remainder/divisor/quotient state.  This breaks the old
    // negate+compare+increment+exponent chain that ran in the issue cycle.
    logic signed [40:0] div_n41_s, div_d41_s;
    logic [40:0]        div_n_mag_c, div_d_mag_c;
    logic               div_short_c;

    logic [40:0]        div_n_mag_q, div_d_mag_q;
    logic               div_short_q;

    logic               div_inc_c;
    logic [31:0]        div_qe_base_c, div_qe_plus1_c, div_qe_c;
    logic signed [63:0] div_rem_c, div_div_c;
    logic [39:0]        div_bitmask_c;
    logic [1:0]         div_init_q;

    always_comb begin
        // Phase A: 41-bit magnitudes of the signed mantissas.
        div_n41_s   = acc_q[40:0];
        div_d41_s   = val_q[40:0];
        div_n_mag_c = div_n41_s[40] ? -div_n41_s : div_n41_s;
        div_d_mag_c = div_d41_s[40] ? -div_d41_s : div_d41_s;
        div_short_c = (val_q[40:0] == 41'h8000000000);

        // Phase B: compare the registered magnitudes and form the exponent
        // in parallel.  base and base+1 are both computed unconditionally so
        // the conditional increment only selects a mux; it must not be added
        // into the 32-bit carry chain that follows the compare.
        div_inc_c     = (div_n_mag_q >= div_d_mag_q);
        div_qe_base_c = me_exp(acc_q) - me_exp(val_q) + 32'd64;
        div_qe_plus1_c = div_qe_base_c + 32'd1;
        div_qe_c      = (div_short_q || div_inc_c)
                        ? div_qe_plus1_c : div_qe_base_c;
        div_rem_c = (div_short_q || div_inc_c)
                    ? me_man(acc_q)
                    : (me_man(acc_q) << 1);
        div_div_c = div_short_q ? 64'sd0 : (me_man(val_q) << 1);
        div_bitmask_c = div_short_q ? 40'd0 : 40'h8000000000;
    end

    // Registered slow-path next state.  The grouped DIV step and the
    // PACK/UNPACK group muxes are combinational functions of the current
    // registers; result capture happens one cycle after the last group.
    div_state_t    div_next_c;
    unpack_state_t unpack_next_c;
    logic [47:0]   pack_next_c;
    logic [5:0]    pack_base;
    logic [5:0]    unpack_base;

    always_comb begin
        div_state_t cur;
        cur.rem     = rem_q;
        cur.quot    = quot_q;
        cur.bitmask = bitmask_q;
        cur.stop    = stop_q;
        div_next_c  = fpu_div_group_step(cur, div_q);
    end

    // One shared 8-bit group datapath per operation; step_q selects the
    // 8-bit slice instead of instantiating six copies of the group loop.
    always_comb begin
        pack_base   = (step_q < PACK_GROUPS) ? {step_q[2:0], 3'b000} : 6'd0;
        pack_next_c = fpu_pack_group8(res48_q,
                                      acc_q[pack_base +: 8],
                                      val_q[pack_base +: 8]);
    end

    always_comb begin
        unpack_base   = (step_q < PACK_GROUPS)
                        ? (6'd40 - {step_q[2:0], 3'b000}) : 6'd40;
        unpack_next_c = fpu_unpack_group8(res48_q, v_q,
                                          val_q[unpack_base +: 8]);
    end

    logic [96:0] slow_final;
    logic [63:0] div_zero_test;
    logic [5:0]  anx_hb;
    logic [5:0]  anx_msb;

    always_comb begin
        slow_final    = {1'b0, prev_y_q, 48'd0};
        div_zero_test = {16'd0, val_q} ^ ({16'd0, val_q} << 1);
        anx_hb        = 6'd48;
        anx_msb       = 6'd48;

        case (op_q)
            FPU_PACK: begin
                slow_final = {1'b0, 48'd0, res48_q};
            end
            FPU_UNPACK: begin
                slow_final = {1'b0, 48'd0, res48_q};
            end
            FPU_COUNT: begin
                // fpu_count_ones(acc) -> 48-bit value -> cyclic add.
                slow_final = {1'b0, 48'd0,
                              fpu_cyclic_add({42'd0, fpu_popcount48(acc_q)},
                                             val_q)};
            end
            FPU_ANX: begin
                if (acc_q != 48'd0) begin
                    anx_msb   = fpu_msb48(acc_q);        // msb index 0..47
                    anx_hb    = 6'd48 - anx_msb;         // fpu_highest_bit
                    // fpu_exec keeps only sh[47:0] from fpu_shift for ANX.
                    // That is y4 = acc << (48 - anx_msb), i.e. a pure left
                    // shift; for anx_msb = 0 the amount is 48 and the result
                    // is zero, matching fpu_shift's nbits == 0 branch.  Using
                    // only the left half removes the unused right-shift path
                    // of the bidirectional barrel shifter from the slow path.
                    slow_final = {1'b0, (acc_q << (6'd48 - anx_msb)),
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
    logic [127:0] mul_p_c;

    // Issue-stage ADD-family prologue: operand negation, exponent compare,
    // swap and alignment.  This is the *first* half of the old fpu_add
    // prologue, evaluated from the issue inputs so the 41-bit negate and the
    // 41-bit mantissa add land in different clock cycles without adding a
    // fast-path cycle.
    fpu_add_align_t add_align_c;
    logic signed [63:0] add_m1_c, add_m2_c, add_tm_c;
    logic [31:0] add_e1_c, add_e2_c, add_te_c;
    logic [31:0] add_diff_c, add_d2_c;
    logic [47:0] add_y_c;
    logic [63:0] add_yy_c;
    logic        add_rflag_c, add_neg_c;

    always @(op_i or acc_i or val_i) begin
        add_m1_c = me_man(acc_i);
        add_e1_c = me_exp(acc_i);
        add_m2_c = me_man(val_i);
        add_e2_c = me_exp(val_i);
        if (!((op_i == FPU_REVSUB) || (op_i == FPU_AMX))) begin
            if ((op_i == FPU_SUB) || (op_i == FPU_AMX))
                add_m2_c = -add_m2_c;
        end else begin
            if (!((op_i == FPU_SUB) || (op_i == FPU_AMX))) begin
                add_m1_c = -add_m1_c;
            end else begin
                if (add_m1_c[41])
                    add_m1_c = -add_m1_c;
                if (!add_m2_c[41])
                    add_m2_c = -add_m2_c;
            end
        end
        add_diff_c = 32'($signed({1'b0, add_e1_c}) -
                         $signed({1'b0, add_e2_c}));
        if (add_diff_c[31]) begin
            add_diff_c = -add_diff_c;
        end else begin
            add_tm_c = add_m1_c; add_m1_c = add_m2_c; add_m2_c = add_tm_c;
            add_te_c = add_e1_c; add_e1_c = add_e2_c; add_e2_c = add_te_c;
        end
        add_y_c = 48'd0;
        add_rflag_c = 1'b0;
        add_neg_c = add_m1_c[41];
        if (add_diff_c == 32'd0) begin
            // No alignment or remainder.
        end else if (add_diff_c <= 32'd40) begin
            add_yy_c = (add_m1_c << (40 - add_diff_c)) & B40;
            add_y_c = add_yy_c[47:0];
            add_rflag_c = (add_y_c != 48'd0);
            add_m1_c = ((add_m1_c >>> add_diff_c) |
                        (add_neg_c ? (-64'sd1 << (40 - add_diff_c))
                                   : 64'sd0)) & B42;
        end else if (add_diff_c <= 32'd80) begin
            add_d2_c = add_diff_c - 32'd40;
            add_rflag_c = (add_m1_c != 0);
            add_yy_c = ((add_m1_c >>> add_d2_c) |
                        (add_neg_c ? (-64'sd1 << (40 - add_d2_c))
                                   : 64'sd0)) & B40;
            add_y_c = add_yy_c[47:0];
            add_m1_c = add_neg_c ? $signed(B42) : 64'sd0;
        end else begin
            add_rflag_c = (add_m1_c != 0);
            if (add_neg_c) begin
                add_y_c = 48'hFFFFFFFFFF;
                add_m1_c = $signed(B42);
            end else begin
                add_y_c = 48'd0;
                add_m1_c = 64'sd0;
            end
        end
        add_align_c.m1    = add_m1_c;
        add_align_c.m2    = add_m2_c;
        add_align_c.ex    = add_e2_c;
        add_align_c.y     = add_y_c;
        add_align_c.rflag = add_rflag_c;
    end

    // Stage-1/2 registers of the fast path.  The multiplier pre-cone is split
    // twice: the issue edge registers the absolute-value magnitudes (the
    // 41-bit conditional negate), and the next edge registers the raw
    // magnitude partial products (the multiplier array).  The carry-propagate
    // finish and the fpu_multiply prologue then run in their own cycle, and
    // fpu_norm in the last one.  The cost is one extra result-ready cycle for
    // MUL only; the slow DIV/PACK/UNPACK state machines are unchanged.
    fpu_mul_pre_t mul_pre_q;
    // Issue-stage operand magnitudes for MUL.  Registering |me_man(acc)| and
    // |me_man(val)| moves the 41-bit conditional negate out of the multiplier
    // cycle; the partial products then start from a clean register output.
    fpu_mul_mag_t mul_mag_q;
`ifdef BESM6_GOWIN_DSP
    logic [127:0] mul_p;
    logic [127:0] mul_p_q;
`endif
    logic [14:0]  imm_q;
    logic         fast_mid_q;
    // Issue-stage image of the ADD-family prologue.  Capturing the
    // negated/swapped/aligned operands here (rather than re-deriving them in
    // stage 2) keeps each of the two 41-bit carry chains in its own cycle.
    fpu_add_align_t add_align_q;
    logic           add_fast_q;

    // Second half of the ADD-family prologue: the single 41-bit add and
    // post-shift from the issue-stage alignment register.
    fpu_fast_pre_t add_finish_c;
    logic signed [63:0] add_sum_c;
    logic               add_shift_c;

    always @(add_align_q.m1 or add_align_q.m2 or add_align_q.ex or
             add_align_q.y or add_align_q.rflag or r_q or prev_y_q) begin
        add_sum_c   = add_align_q.m1 + add_align_q.m2;
        add_shift_c = add_sum_c[40] ^ add_sum_c[41];
        add_finish_c.use_norm = 1'b1;
        add_finish_c.yta      = 1'b0;
        add_finish_c.ex       = add_align_q.ex + (add_shift_c ? 32'd1 : 32'd0);
        add_finish_c.man      = add_shift_c ? (add_sum_c >>> 1) : add_sum_c;
        add_finish_c.y        = add_shift_c
            ? ((add_align_q.y >> 1) |
               (add_sum_c[0] ? 48'h8000000000 : 48'd0))
            : add_align_q.y;
        add_finish_c.rflag    = add_shift_c
            ? (add_align_q.rflag | add_sum_c[0]) : add_align_q.rflag;
        add_finish_c.r        = r_q;
        add_finish_c.prev_y   = prev_y_q;
        add_finish_c.bypass   = {1'b0, prev_y_q, 48'd0};
    end

`ifdef BESM6_GOWIN_DSP
    // Gowin area build: the MULT12X12 array is combinational but is not the
    // timing target, so it keeps a single registered finished product.
    besm6_fpu_mul u_fpu_mul (
        .acc(acc_i),
        .val(val_i),
        .p(mul_p)
    );
    assign mul_p_c = mul_p_q;
`else
    // Default build: stage 1 registers {hi, lo, neg}; stage 2 runs the exact
    // me_multiply tail.
    assign mul_p_c = me_multiply_finish(mul_pre_q);
`endif

    assign fast_pre_c = fpu_fast_pre(op_q, acc_q, val_q, r_q, prev_y_q,
                                     imm_q, mul_p_c);
    assign fast_res   = fpu_fast_finish(fast_pre_q);

    assign issue_ready_o  = !busy_q && !done_q && !fast_pend_q &&
                            !fast_mid_q && !fast_mulp_q;
    assign result_valid_o = done_q;
    assign busy_o         = busy_q;
    assign result_o       = result_q;

    // ------------------------------------------------------------------
    // One operation at a time.  The non-MUL fast path takes three cycles: the
    // issue edge captures the operands (and the ADD alignment), the next edge
    // captures the stage-2 tuple, and the third edge captures the stage-3
    // result and raises result_valid_o.  MUL takes one more cycle: the issue
    // edge captures the operand magnitudes, the next edge captures the raw
    // magnitude partial products, the third edge captures the prologue tuple,
    // and the fourth edge captures the result.  fast_mid_q/fast_mulp_q/
    // fast_pend_q hold issue_ready_o low so a second operation cannot
    // overwrite a stage.  busy_o stays low here; the core waits on
    // result_valid_o/fpu_pending for the fast-path latency.
    // ------------------------------------------------------------------
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            busy_q    <= 1'b0;
            done_q    <= 1'b0;
            fast_pend_q <= 1'b0;
            fast_mid_q  <= 1'b0;
            fast_mulp_q <= 1'b0;
            fast_pre_q <= '0;
            mul_pre_q  <= '0;
            mul_mag_q  <= '0;
`ifdef BESM6_GOWIN_DSP
            mul_p_q    <= '0;
`endif
            add_align_q <= '0;
            add_fast_q  <= 1'b0;
            imm_q      <= 15'd0;
            op_q      <= FPU_NONE;
            acc_q     <= 48'd0;
            val_q     <= 48'd0;
            prev_y_q  <= 48'd0;
            r_q       <= 6'd0;
            step_q    <= 6'd0;
            res48_q   <= 48'd0;
            v_q       <= 48'd0;
            rem_q     <= 64'sd0;
            div_q     <= 64'sd0;
            quot_q    <= 64'sd0;
            qe_q      <= 32'd0;
            bitmask_q <= 40'd0;
            stop_q    <= 1'b0;
            div_init_q  <= 2'd0;
            div_n_mag_q <= 41'd0;
            div_d_mag_q <= 41'd0;
            div_short_q <= 1'b0;
            result_q  <= {1'b0, 48'd0, 48'd0};
        end else if (clear_i) begin
            busy_q      <= 1'b0;
            done_q      <= 1'b0;
            fast_pend_q <= 1'b0;
            fast_mid_q  <= 1'b0;
            fast_mulp_q <= 1'b0;
            add_fast_q  <= 1'b0;
            div_init_q  <= 2'd0;
        end else if (ack_i) begin
            busy_q      <= 1'b0;
            done_q      <= 1'b0;
            fast_pend_q <= 1'b0;
            fast_mid_q  <= 1'b0;
            fast_mulp_q <= 1'b0;
            add_fast_q  <= 1'b0;
            div_init_q  <= 2'd0;
        end else if (busy_q) begin
            case (op_q)
                FPU_DIV: begin
                    if (div_init_q == 2'd1) begin
                        // Init phase A: capture the operand magnitudes and
                        // the exact-divisor test.
                        div_n_mag_q <= div_n_mag_c;
                        div_d_mag_q <= div_d_mag_c;
                        div_short_q <= div_short_c;
                        div_init_q  <= 2'd2;
                    end else if (div_init_q == 2'd2) begin
                        // Init phase B: compare magnitudes, form qe, and load
                        // the divider's initial state.  For the 2^39 exact
                        // divisor, jump straight to the finalize step.
                        qe_q        <= div_qe_c;
                        quot_q      <= div_short_q ? div_rem_c : 64'sd0;
                        rem_q       <= div_rem_c;
                        div_q       <= div_div_c;
                        bitmask_q   <= div_bitmask_c;
                        stop_q      <= 1'b0;
                        step_q      <= div_short_q
                                       ? DIV_ITERATIONS_Q : 6'd0;
                        div_init_q  <= 2'd0;
                    end else if (step_q < DIV_ITERATIONS_Q) begin
                        // Apply DIV_STEPS_PER_CYCLE non-restoring iterations
                        // per clock.  Once the early `stop` fires every
                        // remaining quotient bit is zero, so finalize on the
                        // next edge.
                        rem_q     <= div_next_c.rem;
                        quot_q    <= div_next_c.quot;
                        bitmask_q <= div_next_c.bitmask;
                        stop_q    <= div_next_c.stop;
                        step_q    <= div_next_c.stop
                                     ? DIV_ITERATIONS_Q
                                     : (step_q + 6'd1);
                    end else begin
                        result_q <= slow_final;
                        done_q   <= 1'b1;
                        busy_q   <= 1'b0;
                    end
                end
                FPU_PACK: begin
                    // Six 8-bit groups (ascending), then finalize.
                    if (step_q < PACK_GROUPS) begin
                        res48_q <= pack_next_c;
                        step_q  <= step_q + 6'd1;
                    end else begin
                        result_q <= slow_final;
                        done_q   <= 1'b1;
                        busy_q   <= 1'b0;
                    end
                end
                FPU_UNPACK: begin
                    // Six 8-bit groups (descending), then finalize.
                    if (step_q < PACK_GROUPS) begin
                        res48_q <= unpack_next_c.res;
                        v_q     <= unpack_next_c.v;
                        step_q  <= step_q + 6'd1;
                    end else begin
                        result_q <= slow_final;
                        done_q   <= 1'b1;
                        busy_q   <= 1'b0;
                    end
                end
                FPU_COUNT, FPU_ANX: begin
                    // Fully parallel popcount / leading-one + shift; the
                    // result is captured on the first cycle after issue.
                    result_q <= slow_final;
                    done_q   <= 1'b1;
                    busy_q   <= 1'b0;
                end
                default: begin
                    // Defensive: only slow ops enter busy_q.
                    result_q <= slow_final;
                    done_q   <= 1'b1;
                    busy_q   <= 1'b0;
                end
            endcase
        end else if (fast_pend_q) begin
            // Final fast stage: normalize/round/pack the registered tuple.
            result_q    <= fast_res;
            done_q      <= 1'b1;
            fast_pend_q <= 1'b0;
            busy_q      <= 1'b0;
        end else if (fast_mulp_q) begin
            // MUL stage 3: turn the registered {hi, lo, neg} partial products
            // into the fpu_multiply prologue tuple.  The DSP build registered
            // the finished product at issue instead, but runs this stage too
            // so the fast-path latency contract is identical in both builds.
            fast_pre_q  <= fast_pre_c;
            fast_mulp_q <= 1'b0;
            fast_pend_q <= 1'b1;
        end else if (fast_mid_q) begin
            // Stage 2.  For MUL this forms the raw magnitude partial products
            // from the magnitudes registered at issue, so the multiplier array
            // starts at a register output instead of the issue operand muxes.
            // For every other fast op it turns the registered operand tuple
            // into the exact (ex, man, y, rflag) image that fpu_norm consumes;
            // for ADD/SUB/REVSUB/AMX the alignment was captured at issue, so
            // this state contains only the 41-bit add and its post-shift.
            if (add_fast_q) begin
                fast_pre_q <= add_finish_c;
                fast_mid_q  <= 1'b0;
                fast_pend_q <= 1'b1;
            end else if (op_q == FPU_MUL) begin
`ifndef BESM6_GOWIN_DSP
                mul_pre_q   <= me_multiply_prod(mul_mag_q);
`endif
                fast_mid_q  <= 1'b0;
                fast_mulp_q <= 1'b1;
            end else begin
                fast_pre_q <= fast_pre_c;
                fast_mid_q  <= 1'b0;
                fast_pend_q <= 1'b1;
            end
            add_fast_q  <= 1'b0;
        end else if (issue_valid_i) begin
            op_q      <= op_i;
            acc_q     <= acc_i;
            val_q     <= val_i;
            prev_y_q  <= prev_y_i;
            r_q       <= r_i;
            imm_q     <= imm_i;
            // MUL stage 1: only the absolute-value magnitudes and the product
            // sign are registered here.  Both carry chains (the 41-bit
            // conditional negate and the multiplier array) are therefore in
            // later cycles; the issue cone ends at this register.
            mul_mag_q <= me_multiply_mag(me_man(acc_i), me_man(val_i));
`ifdef BESM6_GOWIN_DSP
            mul_p_q   <= mul_p;
`endif
            add_fast_q  <= (op_i == FPU_ADD) || (op_i == FPU_SUB) ||
                           (op_i == FPU_REVSUB) || (op_i == FPU_AMX);
            add_align_q <= add_align_c;
            step_q    <= 6'd0;
            res48_q   <= 48'd0;
            v_q       <= acc_i;
            stop_q    <= 1'b0;
            div_init_q <= 2'd0;

            if (fpu_is_slow(op_i)) begin
                busy_q      <= 1'b1;
                done_q      <= 1'b0;
                fast_pend_q <= 1'b0;
                fast_mid_q  <= 1'b0;
                // DIV runs two initialization cycles before the first
                // non-restoring step: operands -> magnitudes -> compare/qe.
                if (op_i == FPU_DIV)
                    div_init_q <= 2'd1;
            end else begin
                // Stage 1: operands (and, for MUL, the operand magnitudes)
                // are registered; the prologue/partial products follow in the
                // next state and fpu_norm in the last one.
                fast_pre_q  <= '0;
                fast_mid_q  <= 1'b1;
                fast_pend_q <= 1'b0;
                fast_mulp_q <= 1'b0;
                busy_q      <= 1'b0;
                done_q      <= 1'b0;
            end
        end
    end

endmodule

`endif  // BESM6_FPU_UNIT_SV
