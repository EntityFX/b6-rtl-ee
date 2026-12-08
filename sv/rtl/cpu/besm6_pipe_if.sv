// IF stage of the four-stage pipeline (M1).
//
// Owns the speculative fetch PC {if_pc_k, if_pc_h}.  K is the word address
// and H selects the halfword: H=0 means the left half [47:24], H=1 means the
// right half [23:0].  The fetch returns a whole 48-bit word, so IF reuses it
// for both halves:
//
//   * when PC is {K,0} and a fetch is accepted, IF pushes {word,K,0,fault}
//     immediately and captures the word in a small half-word holding register;
//   * on the next cycle (which is also the bus re-arm cycle) IF pushes the
//     captured {word,K,1,fault} and advances the PC to {K+1,0};
//   * when PC is {K,1} with no held word (a redirect/boot straight to the odd
//     half), the fetch is pushed as {word,K,1,fault} and the PC advances to
//     {K+1,0}.
//
// One bus request therefore fills both halves of a word for straight-line
// code, halving the fetch transaction count.  The two FIFO pushes are issued
// on consecutive cycles (the FIFO accepts at most one push per cycle); the
// holding register bridges them and is only used when the second half has not
// been pushed yet.  The PC still visits {K,1} for one cycle exactly like the
// old per-half model, so the externally visible {K,H} stream is unchanged.
//
// Priorities, highest first:
//   1. rst
//   2. boot_load_i          - bootstrap K/H, discard any held half
//   3. redirect_i           - EX branch / vector redirect, consume
//                             redirect_k_i/redirect_h_i, discard held half
//   4. ext_skip_half_i      - a left-half extracode consumes the whole word:
//                             if PC is on H=1, drop that right half (held or
//                             not) and move to {K+1,0}.  If PC is already on
//                             H=0 the next fetch is already the next word, so
//                             PC holds.
//   5. flush_i              - suppress the request, hold the PC and discard
//                             any held half; the core flushes the FIFO too
//   6. held-half push       - push the captured right half, then advance K
//   7. fetch handshake      - push the fetched half and advance H/K
//
// `flush_i` suppresses the request and holds the PC; a real flush is always
// paired with a redirect (or with the core's flush-all which clears the
// FIFO).  Fetch faults are tagged per entry; the reused half inherits the
// fault of the single word fetch, which is exact because the fault is a
// word-level attribute.  The commit stage decides what to do with the fault.
//
// Request re-arm: the SoC-bus fetch master (`besm6_bus`) has a no-reissue
// rule - it must observe `req` low for one cycle after `ready` before it can
// accept the next request.  A stage that simply holds `req` high therefore
// stalls forever after the first response.  IF drops the request for exactly
// one cycle after every accepted bus fetch.  That same cycle is used to push
// the held right half, so the re-arm no longer costs a separate fetch slot.
//
// `fifo_full_i` is the *effective* full indication from the core: the core
// passes `full && !pop`, so a simultaneous FIFO pop and IF push is allowed
// in the same cycle.  When it is high, IF deasserts the request, holds the
// PC (and any held half) until room appears.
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

    // Real MMU integration.  fetch_addr_o is the *physical* address driven on
    // the memory port; fetch_vaddr_o is the virtual PC kept in the FIFO entry.
    // fetch_prot_i marks the current PC as non-executable: no bus request and
    // no half push is issued while it is high, but the PC and any older held
    // half are preserved (the core stops fetching and lets the pipe drain
    // before taking the instruction-protection trap).
    input  logic [ADDR_W-1:0]      fetch_paddr_i,
    input  logic                   fetch_use_paddr_i = 1'b0,
    input  logic                   fetch_prot_i = 1'b0,
    input  logic                   fetch_stop_i = 1'b0,
    output logic [ADDR_W-1:0]      fetch_vaddr_o,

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

    // Right-half holding register.  It is only valid while PC is {K,1}: the
    // left half was pushed when the word was fetched and the right half is
    // still waiting for its own FIFO push.
    logic              hold_valid_q;
    logic [WORD_W-1:0] hold_word_q;
    logic              hold_fault_q;

    logic              bus_push;
    logic              hold_push;

    assign if_pc_k_o = pc_k_q;
    assign if_pc_h_o = pc_h_q;
    assign fetch_addr_o = fetch_use_paddr_i ? fetch_paddr_i : pc_k_q;
    assign fetch_vaddr_o = pc_k_q;

    // A redirect, an extracode half-skip or a boot consumes this cycle; no
    // fetch is issued.  A full FIFO also suppresses the request.  While a
    // held right half is pending the bus must stay idle: the next request
    // would re-fetch the same word and duplicate the entry.  `fetch_rearm_q`
    // is the deliberate one-cycle gap after an accepted bus fetch that lets
    // the bus clear its no-reissue latch; the held-half push runs in it.
    // fetch_prot_i (MMU instruction protection) and fetch_stop_i (drain for a
    // pending protection trap) suppress the bus request but still allow an
    // older held half to be pushed, so no younger work is lost or duplicated.
    assign fetch_req_o = !flush_i && !redirect_i && !ext_skip_half_i &&
                         !boot_load_i && !fifo_full_i && !fetch_rearm_q &&
                         !hold_valid_q && !fetch_prot_i && !fetch_stop_i;

    assign bus_push  = fetch_req_o && fetch_ready_i;
    assign hold_push = hold_valid_q && !flush_i && !redirect_i &&
                       !ext_skip_half_i && !boot_load_i && !fifo_full_i;

    // The FIFO takes one entry per cycle: a fetched half or the held second
    // half.  They are mutually exclusive because a bus fetch is requested
    // only when no half is held.
    assign fifo_push_o  = bus_push || hold_push;
    assign fifo_entry_o = hold_push
        ? {hold_word_q, pc_k_q, 1'b1, hold_fault_q}
        : {fetch_data_i, pc_k_q, pc_h_q, fetch_fault_i};

    assign fifo_invalidate_valid_o = invalidate_valid_i;
    assign fifo_invalidate_addr_o  = invalidate_addr_i;

    // "Stalled" means the stage wants to fetch (or still owes a held half)
    // but cannot make progress because the FIFO has no room or memory has not
    // accepted the request.  A deliberate redirect/flush is not a stall.
    assign stalled_o = !flush_i && !redirect_i && !ext_skip_half_i &&
                       !boot_load_i &&
                       (fifo_full_i || (fetch_req_o && !fetch_ready_i));

    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            pc_k_q <= RESET_K;
            pc_h_q <= 1'b0;
            fetch_rearm_q <= 1'b0;
            hold_valid_q <= 1'b0;
            hold_word_q <= {WORD_W{1'b0}};
            hold_fault_q <= 1'b0;
        end else begin
            // Only a real bus fetch needs the no-reissue gap.  The held-half
            // push reuses that gap and must not extend it.
            fetch_rearm_q <= bus_push;

            if (boot_load_i) begin
                pc_k_q <= boot_k_i;
                pc_h_q <= boot_h_i;
                hold_valid_q <= 1'b0;
            end else if (redirect_i) begin
                pc_k_q <= redirect_k_i;
                pc_h_q <= redirect_h_i;
                hold_valid_q <= 1'b0;
            end else if (ext_skip_half_i) begin
                // A left-half extracode has already advanced H to 1.  Drop
                // the right half (captured or not) and restart at the next
                // word.
                hold_valid_q <= 1'b0;
                if (pc_h_q) begin
                    pc_k_q <= pc_k_q + {{(ADDR_W-1){1'b0}}, 1'b1};
                    pc_h_q <= 1'b0;
                end
            end else if (flush_i) begin
                // Hold the PC; the core flushes the FIFO, so the speculative
                // held half belongs to the discarded stream.
                hold_valid_q <= 1'b0;
            end else if (hold_push) begin
                pc_k_q <= pc_k_q + {{(ADDR_W-1){1'b0}}, 1'b1};
                pc_h_q <= 1'b0;
                hold_valid_q <= 1'b0;
            end else if (bus_push) begin
                if (pc_h_q) begin
                    pc_k_q <= pc_k_q + {{(ADDR_W-1){1'b0}}, 1'b1};
                    pc_h_q <= 1'b0;
                end else begin
                    pc_h_q <= 1'b1;
                    hold_valid_q <= 1'b1;
                    hold_word_q <= fetch_data_i;
                    hold_fault_q <= fetch_fault_i;
                end
            end
        end
    end

endmodule

`endif  // BESM6_PIPE_IF_SV
