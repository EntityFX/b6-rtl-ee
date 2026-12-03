// Instruction fetch FIFO for the four-stage pipeline (M1).
//
// The FIFO stores fetched words together with the word address, the selected
// half and the fetch-fault tag.  This is the plan's `{addr[14:0], word[47:0]}`
// entry plus the two IF/ID fields that the plan needs (`h` and
// `fetch_fault`).  The 24-bit instruction half is selected later in IF/ID:
//
//   entry = { word[47:0], word_addr[14:0], h, fetch_fault }
//
// Storage is an explicit age-ordered queue.  Data words live in fixed slots
// (`entry_q[i]`); a small `order_q` array stores the slot numbers from oldest
// to youngest.  A push writes the data slot and appends its slot number; a
// pop removes `order_q[0]`; an invalidate removes every matching slot number.
// Only the 2-3 bit slot indices are compacted, not the 65-bit data words, so
// the wide `next_q` mux chain that used to dominate the ECP5 critical path is
// gone.  `entry_o` is a single 4:1/8:1 data mux selected by the registered
// `order_q[0]`.
//
// External semantics are identical to the original compacting shift queue:
//
//   * `entry_o` is the oldest entry and is valid only when `empty_o` is low;
//   * a push and a pop in the same cycle both take effect (the popped head is
//     removed, then the new entry is appended);
//   * a push while full is ignored; a simultaneous pop (or an invalidate that
//     frees a slot) makes room and the push is accepted;
//   * `invalidate_valid_i` drops every queued entry whose word address equals
//     `invalidate_addr_i`.  The invalidation is applied to the entries that
//     were present at the start of the cycle; a simultaneous push is appended
//     afterwards and survives even if it has the same address;
//   * `flush_i` synchronously clears the queue, `rst` is asynchronous.
//
// The module is purely synchronous (no latches).
`ifndef BESM6_FETCH_FIFO_SV
`define BESM6_FETCH_FIFO_SV

module besm6_fetch_fifo #(
    parameter int DEPTH  = 4,          // 4 (default) or 8
    parameter int WORD_W = 48,
    parameter int ADDR_W = 15,
    parameter int CNT_W  = $clog2(DEPTH + 1),
    parameter int ENTRY_W = WORD_W + ADDR_W + 2
) (
    input  logic                     clk,
    input  logic                     rst,
    input  logic                     flush_i,       // synchronous clear
    input  logic                     push_i,
    input  logic [ENTRY_W-1:0]       entry_i,
    input  logic                     pop_i,
    output logic [ENTRY_W-1:0]       entry_o,
    input  logic                     invalidate_valid_i,
    input  logic [ADDR_W-1:0]        invalidate_addr_i,
    output logic                     full_o,
    output logic                     empty_o,
    output logic [CNT_W-1:0]         count_o
);
    // Field offsets in entry_i/entry_o.  The packed order is
    // {word, word_addr, h, fetch_fault}; fault is the least-significant bit.
    localparam int ADDR_LSB = 2;
    localparam int PTR_W = (DEPTH <= 1) ? 1 : $clog2(DEPTH);

    logic [ENTRY_W-1:0] entry_q [0:DEPTH-1];
    logic [PTR_W-1:0]   order_q [0:DEPTH-1];
    logic [PTR_W-1:0]   next_order [0:DEPTH-1];
    logic [CNT_W-1:0]   count_q;
    logic [CNT_W-1:0]   next_count;

    logic [DEPTH-1:0]   inv_match;   // per data slot, address matches
    logic [DEPTH-1:0]   slot_used;   // per data slot, in next_order
    logic [PTR_W-1:0]   free_slot;
    logic               push_ok;
    int                 nxt;

    assign full_o  = (count_q == DEPTH[CNT_W-1:0]);
    assign empty_o = (count_q == {CNT_W{1'b0}});
    assign count_o = count_q;

    // Oldest entry is order_q[0]; the data mux is selected by a register.
    assign entry_o = empty_o ? {ENTRY_W{1'b0}} : entry_q[order_q[0]];

    // Invalidate comparison is per physical data slot, not per queue position.
    always_comb begin
        for (int i = 0; i < DEPTH; i++) begin
            inv_match[i] = invalidate_valid_i &&
                           (entry_q[i][ADDR_LSB +: ADDR_W] == invalidate_addr_i);
        end
    end

    // Compact only the slot indices.  The loop visits the old queue from
    // oldest to youngest, skips the popped head and invalidated entries, then
    // appends a new slot for a simultaneous push if a slot is free.
    always_comb begin
        nxt = 0;
        for (int i = 0; i < DEPTH; i++) begin
            next_order[i] = {PTR_W{1'b0}};
        end

        if (flush_i) begin
            next_count = {CNT_W{1'b0}};
            push_ok    = 1'b0;
            free_slot  = {PTR_W{1'b0}};
            slot_used  = {DEPTH{1'b0}};
        end else begin
            for (int i = 0; i < DEPTH; i++) begin
                if ((i < count_q) &&
                    !(pop_i && (i == 0)) &&
                    !inv_match[order_q[i]]) begin
                    next_order[nxt] = order_q[i];
                    nxt = nxt + 1;
                end
            end

            // Pick the lowest free data slot for a simultaneous push.  It is
            // only meaningful when push_ok is high.  Iterating downward lets
            // the final assignment select the lowest free index without a
            // combinational feedback variable.
            slot_used = {DEPTH{1'b0}};
            for (int i = 0; i < DEPTH; i++) begin
                if (i < nxt) begin
                    slot_used[next_order[i]] = 1'b1;
                end
            end
            free_slot = {PTR_W{1'b0}};
            for (int i = DEPTH - 1; i >= 0; i--) begin
                if (!slot_used[i]) begin
                    free_slot = PTR_W'(i);
                end
            end

            push_ok = push_i && (nxt < DEPTH);
            if (push_ok) begin
                next_order[nxt] = free_slot;
                nxt = nxt + 1;
            end

            next_count = CNT_W'(nxt);
        end
    end

    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            count_q <= {CNT_W{1'b0}};
            for (int i = 0; i < DEPTH; i++) begin
                entry_q[i] <= {ENTRY_W{1'b0}};
                order_q[i] <= {PTR_W{1'b0}};
            end
        end else if (flush_i) begin
            count_q <= {CNT_W{1'b0}};
            for (int i = 0; i < DEPTH; i++) begin
                order_q[i] <= {PTR_W{1'b0}};
            end
        end else begin
            count_q <= next_count;
            for (int i = 0; i < DEPTH; i++) begin
                order_q[i] <= next_order[i];
            end
            if (push_ok) begin
                entry_q[free_slot] <= entry_i;
            end
        end
    end

    // Icarus and Verilator accept the parameter checks; synthesis ignores
    // them.  A depth below two would make CNT_W==1 and break full/empty
    // distinctions, so it is rejected at elaboration time.
    initial begin
        if (DEPTH < 2) begin
            $error("besm6_fetch_fifo: DEPTH must be at least 2");
        end
    end

endmodule

`endif  // BESM6_FETCH_FIFO_SV
