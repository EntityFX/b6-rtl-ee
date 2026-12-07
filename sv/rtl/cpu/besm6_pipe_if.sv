// IF stage of the four-stage pipeline (M1).
//
// Owns the speculative fetch PC {if_pc_k, if_pc_h}.  K is the word address
// and H selects the halfword: H=0 means the left half [47:24], H=1 means the
// right half [23:0].  IF issues one word fetch per accepted halfword and
// advances the PC exactly like besm6_arch_regs:
//
//   H=0: push {word,K,0,fault}, next PC = {K,1}
//   H=1: push {word,K,1,fault}, next PC = {K+1,0}
//
// The same 48-bit word is therefore fetched twice when both halves are used;
// that is the simple M1 model.  Fetch-FIFO reuse of the second half is an M2
// optimisation and does not change the IF/ID fields.
//
// Priorities, highest first:
//   1. rst
//   2. boot_load_i          - bootstrap K/H
//   3. redirect_i           - EX branch / vector redirect, consume
//                             redirect_k_i/redirect_h_i
//   4. ext_skip_half_i      - a left-half extracode consumes the whole word:
//                             if PC is on H=1, drop that right half and move
//                             to {K+1,0}.  If PC is already on H=0 the next
//                             fetch is already the next word, so PC holds.
//   5. fetch handshake      - advance H/K and push the FIFO entry
//
// `flush_i` suppresses the request and holds the PC; a real flush is always
// paired with a redirect (or with the core's flush-all which clears the
// FIFO).  Fetch faults are tagged per entry; IF keeps fetching and the
// commit stage decides what to do with the fault (M2/M3).
//
// Request re-arm: the SoC-bus fetch master (`besm6_bus`) has a no-reissue
// rule - it must observe `req` low for one cycle after `ready` before it can
// accept the next request.  A stage that simply holds `req` high therefore
// stalls forever after the first response.  IF drops the request for exactly
// one cycle after every accepted fetch.  The word is already pushed into the
// fetch FIFO on the `ready` edge, so the re-arm cycle only delays the next
// request; it never loses or duplicates the current one.
//
// `fifo_full_i` is the *effective* full indication from the core: the core
// passes `full && !pop`, so a simultaneous FIFO pop and IF push is allowed
// in the same cycle.  When it is high, IF deasserts the request and holds PC.
//
// The self-modifying-store invalidation from MEM-WB is passed through to the
// FIFO.  The core wires these outputs straight to besm6_fetch_fifo.
`ifndef BESM6_PIPE_IF_SV
`define BESM6_PIPE_IF_SV

module besm6_pipe_if #(
    parameter int WORD_W  = 48,
    parameter int ADDR_W  = 15,
    parameter int ENTRY_W = WORD_W + ADDR_W + 2,
    parameter logic [ADDR_W-1:0] RESET_K = 15'o2010
) (
    input  logic                   clk,
    input  logic                   rst,
    input  logic                   boot_load_i,
    input  logic [ADDR_W-1:0]      boot_k_i,
    input  logic                   boot_h_i,
    input  logic                   flush_i,
    input  logic                   redirect_i,
    input  logic [ADDR_W-1:0]      redirect_k_i,
    input  logic                   redirect_h_i,
    input  logic                   ext_skip_half_i,
    input  logic                   fifo_full_i,

    output logic                   fetch_req_o,
    output logic [ADDR_W-1:0]      fetch_addr_o,
    input  logic                   fetch_ready_i,
    input  logic [WORD_W-1:0]      fetch_data_i,
    input  logic                   fetch_fault_i,

    output logic                   fifo_push_o,
    output logic [ENTRY_W-1:0]     fifo_entry_o,

    input  logic                   invalidate_valid_i,
    input  logic [ADDR_W-1:0]      invalidate_addr_i,
    output logic                   fifo_invalidate_valid_o,
    output logic [ADDR_W-1:0]      fifo_invalidate_addr_o,

    output logic [ADDR_W-1:0]      if_pc_k_o,
    output logic                   if_pc_h_o,
    output logic                   stalled_o
);
    logic [ADDR_W-1:0] pc_k_q;
    logic              pc_h_q;
    logic              fetch_rearm_q;

    assign if_pc_k_o = pc_k_q;
    assign if_pc_h_o = pc_h_q;
    assign fetch_addr_o = pc_k_q;

    // A redirect or an extracode half-skip consumes this cycle; no fetch is
    // issued.  A full FIFO also suppresses the request.  `fetch_rearm_q` is
    // the deliberate one-cycle gap after an accepted fetch that lets the bus
    // clear its no-reissue latch.
    assign fetch_req_o = !flush_i && !redirect_i && !ext_skip_half_i &&
                         !fifo_full_i && !fetch_rearm_q;

    assign fifo_push_o  = fetch_req_o && fetch_ready_i;
    assign fifo_entry_o = {fetch_data_i, pc_k_q, pc_h_q, fetch_fault_i};

    assign fifo_invalidate_valid_o = invalidate_valid_i;
    assign fifo_invalidate_addr_o  = invalidate_addr_i;

    // "Stalled" means the stage wants to fetch but cannot make progress
    // because the FIFO has no room or memory has not accepted the request.
    // A deliberate redirect/flush is not a stall.
    assign stalled_o = !flush_i && !redirect_i && !ext_skip_half_i &&
                       (fifo_full_i || (fetch_req_o && !fetch_ready_i));

    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            pc_k_q <= RESET_K;
            pc_h_q <= 1'b0;
            fetch_rearm_q <= 1'b0;
        end else begin
            // Set after every accepted fetch and clears on the next cycle, so
            // fetch_req_o is low for exactly one cycle after `ready`.  This
            // is independent of the PC priority chain below.
            fetch_rearm_q <= fifo_push_o;

            if (boot_load_i) begin
                pc_k_q <= boot_k_i;
                pc_h_q <= boot_h_i;
            end else if (redirect_i) begin
                pc_k_q <= redirect_k_i;
                pc_h_q <= redirect_h_i;
            end else if (ext_skip_half_i) begin
                // A left-half extracode has already advanced H to 1.  Drop the
                // right half and restart at the next word.
                if (pc_h_q) begin
                    pc_k_q <= pc_k_q + {{(ADDR_W-1){1'b0}}, 1'b1};
                    pc_h_q <= 1'b0;
                end
            end else if (fifo_push_o) begin
                if (pc_h_q) begin
                    pc_k_q <= pc_k_q + {{(ADDR_W-1){1'b0}}, 1'b1};
                    pc_h_q <= 1'b0;
                end else begin
                    pc_h_q <= 1'b1;
                end
            end
        end
    end

endmodule

`endif  // BESM6_PIPE_IF_SV
