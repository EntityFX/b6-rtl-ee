// Pipeline operand memory interface (M4a).
//
// This helper reproduces the frozen besm6_memory_if contract and adds the
// architectural store-to-load forwarding that the real SoC memory controller
// provides outside the golden core:
//
//   * eight 48-bit store registers indexed by addr_i[2:0], with the two
//     control bits of the original 50-bit BRZ image hardwired to zero;
//   * a store is recorded only on an accepted handshake
//     (req_i && write_i && ext_ready_i) and never for address zero;
//   * a load of address zero returns zero without a forwarding hit;
//   * a load that matches the full address tag of a live slot returns the
//     newest committed word from that slot instead of ext_rdata_i.  Matching
//     only addr_i[2:0] is not sufficient: two addresses that share the low
//     three bits are distinct words and must not alias.
//
// The external side is still a single ready/valid port.  RAS/CAS, refresh,
// a posted-write queue, drain ordering and single-port fetch/data arbitration
// belong to the SoC controller and are not modelled here (M4b).
`ifndef BESM6_PIPE_MEM_IF_SV
`define BESM6_PIPE_MEM_IF_SV

module besm6_pipe_mem_if (
    input  logic         clk,
    input  logic         rst,
    input  logic         clear_i,
    input  logic         req_i,
    input  logic         write_i,
    input  logic [14:0]  addr_i,
    input  logic [47:0]  wdata_i,
    input  logic         ext_ready_i,
    input  logic [47:0]  ext_rdata_i,

    output logic         ready_o,
    output logic [47:0]  rdata_o,
    output logic         forward_hit_o,
    output logic [49:0]  store_word_o,
    output logic [399:0] store_buffer_flat_o
);
    localparam int SLOTS = 8;

    logic [47:0] store_q [0:SLOTS-1];
    logic [11:0] tag_q   [0:SLOTS-1];
    logic        valid_q [0:SLOTS-1];

    logic [2:0] slot;
    logic       hit;

    genvar si;

    for (si = 0; si < SLOTS; si++) begin : gen_store_flat
        // Control bits 48/49 are hardwired zero in the frozen composite.
        assign store_buffer_flat_o[si*50 +: 50] = {2'b00, store_q[si]};
    end

    assign slot = addr_i[2:0];
    assign ready_o = req_i && ext_ready_i;
    assign store_word_o = {2'b00, wdata_i};

    assign hit = (addr_i != 15'd0) && valid_q[slot] &&
                 (tag_q[slot] == addr_i[14:3]);

    // A write returns the slot image exactly like besm6_memory_if.  A read
    // returns the forwarded word when the full address matches; otherwise it
    // falls through to the external bank.  Address zero is always the zero
    // operand and never forwards.
    assign rdata_o = (addr_i == 15'd0) ? 48'd0
                                      : write_i ? store_q[slot]
                                      : hit ? store_q[slot] : ext_rdata_i;

    assign forward_hit_o = req_i && !write_i && ext_ready_i && hit;

    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            for (int i = 0; i < SLOTS; i++) begin
                store_q[i] <= 48'd0;
                tag_q[i]   <= 12'd0;
                valid_q[i] <= 1'b0;
            end
        end else if (clear_i) begin
            for (int i = 0; i < SLOTS; i++) begin
                store_q[i] <= 48'd0;
                tag_q[i]   <= 12'd0;
                valid_q[i] <= 1'b0;
            end
        end else if (req_i && write_i && ext_ready_i && (addr_i != 15'd0)) begin
            store_q[slot] <= wdata_i;
            tag_q[slot]   <= addr_i[14:3];
            valid_q[slot] <= 1'b1;
        end
    end

endmodule

`endif  // BESM6_PIPE_MEM_IF_SV
