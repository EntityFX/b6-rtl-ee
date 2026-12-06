// NEGATIVE CONTROL COPY, NOT REAL RTL.
//
// Copied from sv/rtl/cpu/besm6_fetch_fifo.sv.  The invalidation comparator uses the
// wrong address (invalidate_addr_i ^ 1), so a matching queued entry survives.
// Only synth/formal tasks may instantiate this file.
//
// Instruction fetch FIFO for the four-stage 4-stage pipeline (M1).
//
// The FIFO stores fetched words together with the word address, the selected
// half and the fetch-fault tag.  This is the plan's `{addr[14:0], word[47:0]}`
// entry plus the two IF/ID fields that the plan needs (`h` and
// `fetch_fault`).  The 24-bit instruction half is selected later in IF/ID:
//
//   entry = { word[47:0], word_addr[14:0], h, fetch_fault }
//
// Storage is a compacting shift queue: entries[0] is the oldest entry.  The
// head is presented combinationally from the head register (a registered
// storage array with a fall-through read of entries[0]); `entry_o` is valid
// only when `empty_o` is low.  A push and a pop in the same cycle both take
// effect (the popped head is removed, then the new entry is appended).  A
// push while full is ignored; callers must use `full_o`.
//
// `invalidate_valid_i` drops every queued entry whose word address equals
// `invalidate_addr_i` (self-modifying-code coherence from MEM-WB).  The
// invalidation is applied to the entries that were present at the start of
// the cycle; a simultaneous push is appended afterwards and survives even if
// it has the same address.  The owner of the store path is responsible for
// flushing/refetching an instruction that is already in IF/ID or EX (M3).
//
// The module is purely synchronous (no latches): flush is synchronous and
// reset is asynchronous, matching the other BESM-6 RTL modules.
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

    logic [ENTRY_W-1:0] entry_q [0:DEPTH-1];
    logic [ENTRY_W-1:0] next_q  [0:DEPTH-1];
    logic [CNT_W-1:0]   count_q;
    logic [CNT_W-1:0]   next_count;
    integer             cmp_wr;

    assign full_o  = (count_q == DEPTH[CNT_W-1:0]);
    assign empty_o = (count_q == {CNT_W{1'b0}});
    assign count_o = count_q;

    // Fall-through read of the oldest entry.  The data itself is registered;
    // only the head mux is combinational.
    assign entry_o       = empty_o ? {ENTRY_W{1'b0}} : entry_q[0];

    // Compact the queue from oldest to youngest.  A fixed loop bound keeps
    // this portable across Icarus, Verilator and Yosys; `cmp_wr` is the
    // compacted write index.  Slots above the new count are cleared so no
    // stale entry can be observed through the head mux.
    always @* begin
        for (int i = 0; i < DEPTH; i++) begin
            next_q[i] = entry_q[i];
        end
        next_count = count_q;
        cmp_wr = 0;

        if (flush_i) begin
            for (int i = 0; i < DEPTH; i++) begin
                next_q[i] = {ENTRY_W{1'b0}};
            end
            next_count = {CNT_W{1'b0}};
        end else begin
            cmp_wr = 0;
            for (int i = 0; i < DEPTH; i++) begin
                // Start after the head when this cycle pops it.  Only real
                // entries are visited; invalidated entries are skipped.
                if ((i >= ((pop_i && (count_q != 0)) ? 1 : 0)) &&
                    (i < count_q) &&
                    !(invalidate_valid_i &&
                      (entry_q[i][ADDR_LSB +: ADDR_W] ==
                       (invalidate_addr_i ^ 15'h0001)))) begin
                    next_q[cmp_wr] = entry_q[i];
                    cmp_wr = cmp_wr + 1;
                end
            end

            if (push_i && (cmp_wr < DEPTH)) begin
                next_q[cmp_wr] = entry_i;
                cmp_wr = cmp_wr + 1;
            end

            for (int i = 0; i < DEPTH; i++) begin
                if (i >= cmp_wr) begin
                    next_q[i] = {ENTRY_W{1'b0}};
                end
            end
            next_count = cmp_wr[CNT_W-1:0];
        end
    end

    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            count_q <= {CNT_W{1'b0}};
            for (int i = 0; i < DEPTH; i++) begin
                entry_q[i] <= {ENTRY_W{1'b0}};
            end
        end else begin
            count_q <= next_count;
            for (int i = 0; i < DEPTH; i++) begin
                entry_q[i] <= next_q[i];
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
