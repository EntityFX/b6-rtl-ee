// Formal wrapper for the four-stage pipeline fetch FIFO
// (synth/formal/besm6_pipe_fetch_fifo_fv_top.sv).
//
// Scope: this harness instantiates the real `besm6_fetch_fifo` unit used by
// `besm6_core_pipe` with a completely free environment.  It does not model the
// rest of the pipeline, the IF PC, or the core commit path.  The properties are
// therefore unit-level FIFO properties, not full pipeline coverage:
//
//   * occupancy never exceeds DEPTH and full/empty match the count;
//   * slots at or above the count are cleared (no stale head can be observed);
//   * a push is ignored when the FIFO is full (no overflow);
//   * flush empties the queue on the next edge;
//   * pop advances the head to the next oldest entry; a push into an empty
//     queue becomes the new head, even when an invalidate is presented in the
//     same cycle (documented push-after-invalidate order);
//   * invalidation removes every queued entry whose word address matches and
//     reduces the count by exactly the number of matches.
//
// The harness uses `read_slang` because the monitor reads the DUT's internal
// compacted slot array (`entry_q`) to state the "no surviving match" and
// "cleared slots" properties directly.  No RTL file is modified.
`default_nettype none
`ifndef BESM6_PIPE_FETCH_FIFO_FV_TOP_SV
`define BESM6_PIPE_FETCH_FIFO_FV_TOP_SV

// Property-group selects.  With no defines the harness checks every property
// (the full BMC and cover tasks).  PIPE_FIFO_SPLIT selects groups explicitly:
// PIPE_FIFO_ON_STRUCT (count/flags), PIPE_FIFO_ON_COUNT (count transitions),
// PIPE_FIFO_ON_SLOTS (cleared slots and empty head), PIPE_FIFO_ON_ORDER
// (head/push/pop payload order), PIPE_FIFO_ON_INV (invalidation) and
// PIPE_FIFO_ON_COVERS.  The control-only PDR task uses STRUCT+COUNT, which
// removes the wide payload observations; no RTL or input assumption changes.
`ifndef PIPE_FIFO_SPLIT
  `define PIPE_FIFO_ON_STRUCT
  `define PIPE_FIFO_ON_COUNT
  `define PIPE_FIFO_ON_SLOTS
  `define PIPE_FIFO_ON_ORDER
  `define PIPE_FIFO_ON_INV
  `define PIPE_FIFO_ON_COVERS
`endif

module besm6_pipe_fetch_fifo_fv_top (
    input  logic        clk,
    input  logic        flush_i,
    input  logic        push_i,
    input  logic [64:0] entry_i,
    input  logic        pop_i,
    input  logic        invalidate_valid_i,
    input  logic [14:0] invalidate_addr_i
);
    localparam int DEPTH   = 4;
    localparam int WORD_W  = 48;
    localparam int ADDR_W  = 15;
    localparam int CNT_W   = 3;
    localparam int ENTRY_W = WORD_W + ADDR_W + 2;
    localparam int ADDR_LSB = 2;

    // Local reset generator, matching the other formal harnesses.  The FIFO
    // itself is held in reset for the first seven sampled edges.
    logic [3:0] reset_cnt;
    logic       rst;
    logic       past_valid;

    initial reset_cnt = 4'd0;
    always_ff @(posedge clk) begin
        if (reset_cnt != 4'd7)
            reset_cnt <= reset_cnt + 4'd1;
    end
    assign rst = (reset_cnt != 4'd7);

    always_ff @(posedge clk) begin
        past_valid <= !rst;
    end

    logic        full_o;
    logic        empty_o;
    logic [CNT_W-1:0] count_o;
    logic [ENTRY_W-1:0] entry_o;

    besm6_fetch_fifo #(
        .DEPTH(DEPTH),
        .WORD_W(WORD_W),
        .ADDR_W(ADDR_W),
        .CNT_W(CNT_W),
        .ENTRY_W(ENTRY_W)
    ) dut (
        .clk(clk),
        .rst(rst),
        .flush_i(flush_i),
        .push_i(push_i),
        .entry_i(entry_i),
        .pop_i(pop_i),
        .entry_o(entry_o),
        .invalidate_valid_i(invalidate_valid_i),
        .invalidate_addr_i(invalidate_addr_i),
        .full_o(full_o),
        .empty_o(empty_o),
        .count_o(count_o)
    );

    // Number of live entries whose word address matches the invalidate port.
    logic [CNT_W-1:0] inv_matches;
    // Same count but excluding the head, used when pop and invalidate coincide.
    logic [CNT_W-1:0] inv_matches_after_pop;

    always_comb begin
        inv_matches = {CNT_W{1'b0}};
        for (int j = 0; j < DEPTH; j++) begin
            if ((j < dut.count_q) &&
                (dut.entry_q[j][ADDR_LSB +: ADDR_W] == invalidate_addr_i))
                inv_matches = inv_matches + 1'b1;
        end
    end

    always_comb begin
        inv_matches_after_pop = {CNT_W{1'b0}};
        for (int j = 1; j < DEPTH; j++) begin
            if ((j < dut.count_q) &&
                (dut.entry_q[j][ADDR_LSB +: ADDR_W] == invalidate_addr_i))
                inv_matches_after_pop = inv_matches_after_pop + 1'b1;
        end
    end

    // Stable copy of slot 1 for the pop-order property.
    logic [ENTRY_W-1:0] fifo_slot_1;
    assign fifo_slot_1 = dut.entry_q[1];

    // Structural invariants (sampled every cycle after reset).
    always_ff @(posedge clk) begin
        if (!rst) begin
`ifdef PIPE_FIFO_ON_STRUCT
            p_count_bound: assert (count_o <= DEPTH[CNT_W-1:0]);
            p_full_matches_count: assert (full_o == (count_o == DEPTH[CNT_W-1:0]));
            p_empty_matches_count: assert (empty_o == (count_o == {CNT_W{1'b0}}));
`endif
`ifdef PIPE_FIFO_ON_SLOTS
            p_empty_head_zero: assert (!empty_o || (entry_o == {ENTRY_W{1'b0}}));
`endif
        end
    end

    // Slots above the count are cleared by the compaction loop.  Constant
    // generate indices keep the assertion portable across the formal tools.
`ifdef PIPE_FIFO_ON_SLOTS
    generate
        for (genvar gi = 0; gi < DEPTH; gi++) begin : g_slot
            always_ff @(posedge clk) begin
                if (!rst && (gi >= dut.count_q)) begin
                    p_slot_above_count_zero: assert (dut.entry_q[gi] == {ENTRY_W{1'b0}});
                end
            end
        end
    endgenerate
`endif

    // Transition properties.  All references to $past(...) describe the state
    // and inputs on the previous sampled edge.
    always_ff @(posedge clk) begin
        if (!rst && past_valid) begin
`ifdef PIPE_FIFO_ON_COUNT
            // Flush has priority over every other operation.
            if ($past(flush_i)) begin
                p_flush_empties: assert (empty_o && (count_o == {CNT_W{1'b0}}));
            end

            // No operation: the occupancy remains unchanged.
            if ($past(!flush_i && !push_i && !pop_i && !invalidate_valid_i)) begin
                p_idle_count: assert (count_o == $past(count_o));
            end

            // A push with room (and no pop/invalidate) adds one entry.
            if ($past(!flush_i && push_i && !pop_i && !invalidate_valid_i &&
                       !full_o)) begin
                p_push_increments: assert (count_o == ($past(count_o) + 1'b1));
            end

            // A push while full is ignored: the count stays at DEPTH.
            if ($past(!flush_i && push_i && !pop_i && !invalidate_valid_i &&
                       full_o)) begin
                p_push_full_ignored: assert (count_o == DEPTH[CNT_W-1:0]);
            end

            // A pop with no push/invalidate removes exactly one entry.
            if ($past(!flush_i && !push_i && pop_i && !invalidate_valid_i &&
                       !empty_o)) begin
                p_pop_decrements: assert (count_o == ($past(count_o) - 1'b1));
            end

            // A simultaneous push and pop keeps the occupancy unchanged.
            if ($past(!flush_i && push_i && pop_i && !invalidate_valid_i &&
                       !empty_o)) begin
                p_push_pop_keeps_count: assert (count_o == $past(count_o));
            end
`endif

`ifdef PIPE_FIFO_ON_ORDER
            // No operation: the head remains unchanged.
            if ($past(!flush_i && !push_i && !pop_i && !invalidate_valid_i)) begin
                p_idle_head: assert (entry_o == $past(entry_o));
            end

            // A push into an empty queue becomes the new head.  This also
            // covers the documented push-after-invalidate order: a freshly
            // appended entry survives even if it has the invalidated address.
            if ($past(!flush_i && push_i && empty_o)) begin
                p_push_into_empty_is_head: assert (entry_o == $past(entry_i));
            end

            // Pop advances to the former second slot.
            if ($past(!flush_i && !push_i && !invalidate_valid_i && pop_i &&
                       !empty_o) && ($past(count_o) > 1)) begin
                p_pop_advances_head: assert (entry_o == $past(fifo_slot_1));
            end
`endif

`ifdef PIPE_FIFO_ON_INV
            // Invalidate-only: the count drops by exactly the number of
            // matching live entries.
            if ($past(!flush_i && !push_i && !pop_i && invalidate_valid_i)) begin
                p_invalidate_count: assert (
                    count_o == ($past(count_o) - $past(inv_matches)));
            end

            // Invalidate with a simultaneous pop: remove the head plus all
            // matching entries after it.
            if ($past(!flush_i && !push_i && pop_i && invalidate_valid_i &&
                       !empty_o)) begin
                p_invalidate_pop_count: assert (
                    count_o == ($past(count_o) - 1'b1 -
                                $past(inv_matches_after_pop)));
            end
`endif
        end
    end

    // No live entry keeps the invalidated address.  A same-cycle push is
    // allowed to append the address again; the property therefore excludes
    // push, and the push-into-empty property above covers the survivor case.
`ifdef PIPE_FIFO_ON_INV
    generate
        for (genvar gj = 0; gj < DEPTH; gj++) begin : g_inv_slot
            always_ff @(posedge clk) begin
                if (!rst && past_valid &&
                    $past(!flush_i && invalidate_valid_i && !push_i) &&
                    (gj < count_o)) begin
                    p_no_invalidated_survivor: assert (
                        dut.entry_q[gj][ADDR_LSB +: ADDR_W] !=
                        $past(invalidate_addr_i));
                end
            end
        end
    endgenerate
`endif

    // Cover the operations whose combination matters for the FIFO contract.
`ifdef PIPE_FIFO_ON_COVERS
    always_ff @(posedge clk) begin
        if (!rst) begin
            cover (empty_o);
            cover (full_o);
            cover (push_i && !full_o);
            cover (push_i && full_o);
            cover (pop_i && !empty_o);
            cover (push_i && pop_i && !empty_o);
            cover (flush_i);
            cover (invalidate_valid_i &&
                   (dut.entry_q[0][ADDR_LSB +: ADDR_W] == invalidate_addr_i) &&
                   (dut.count_q != 0));
            cover (invalidate_valid_i && push_i);
            cover (count_o == DEPTH[CNT_W-1:0] && push_i && pop_i);
        end
    end
`endif
endmodule

`endif  // BESM6_PIPE_FETCH_FIFO_FV_TOP_SV
`default_nettype wire
