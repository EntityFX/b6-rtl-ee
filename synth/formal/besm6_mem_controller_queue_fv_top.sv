// Formal wrapper for besm6_mem_controller queue/ordering safety.
//
// This harness deliberately omits the 48-bit data shadow.  It proves the
// structural contract of the posted-write queue and the single SRAM port with
// free environment inputs:
//
//   * the queue occupancy never exceeds 8 and a store is never accepted when
//     the queue is full;
//   * the controller drains accepted stores in FIFO order, with the address
//     and byte-enable of the corresponding accepted store;
//   * the SRAM port has one transaction at a time and goes idle for at least
//     one sampled cycle between transactions;
//   * request/payload is stable while a transaction stalls;
//   * blocked stores, load/fetch errors, and the refresh hook are labelled
//     correctly.
//
// Data forwarding and full 48-bit payload integrity are checked separately in
// besm6_mem_controller_data_fv_top.sv; keeping the wide data out of this model
// keeps the queue proof small.  The unbounded proof is compositional: the
// *_inv_pdr task proves the shadow-vs-DUT refinement invariants, then the
// *_prove_pdr task proves the public properties with those invariants as
// lemmas.
`default_nettype none
`ifndef BESM6_MEM_CONTROLLER_QUEUE_FV_TOP_SV
`define BESM6_MEM_CONTROLLER_QUEUE_FV_TOP_SV

// Property groups.  With no defines the harness checks everything (the
// original mixed BMC/cover task).  Defining MEM_QUEUE_SPLIT selects groups
// explicitly with MEM_QUEUE_ON_OCC / MEM_QUEUE_ON_PROTO / MEM_QUEUE_ON_HOOK /
// MEM_QUEUE_ON_ORDER.  MEM_QUEUE_ON_INV turns the white-box refinement
// invariants into assertions; MEM_QUEUE_ASSUME_INV turns the same expressions
// into assumptions after the invariant task has proven them.  Splitting only
// removes assertions or adds already-proven lemmas; the DUT and the
// environment assumptions are unchanged.
`ifndef MEM_QUEUE_SPLIT
  `define MEM_QUEUE_ON_OCC
  `define MEM_QUEUE_ON_PROTO
  `define MEM_QUEUE_ON_HOOK
  `define MEM_QUEUE_ON_ORDER
  `define MEM_QUEUE_ON_COVERS
`endif

module besm6_mem_controller_queue_fv_top (
  input logic        clk,

  input logic        data_req_i,
  input logic        data_write_i,
  input logic [23:0] data_addr_i,
  input logic [47:0] data_wdata_i,
  input logic [5:0]  data_be_i,
  input logic [1:0]  data_size_i,

  input logic        fetch_req_i,
  input logic [23:0] fetch_addr_i,

  input logic        mem_ready_i,
  input logic [47:0] mem_rdata_i,
  input logic        mem_error_i,

  input logic        page_write_protect_i,
  input logic        refresh_busy_i
);
  localparam int unsigned QD = 8;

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

  logic        data_ready_o, data_error_o;
  logic [47:0] data_rdata_o;
  logic        fetch_ready_o, fetch_error_o;
  logic [47:0] fetch_rdata_o;
  logic        mem_req_o, mem_write_o;
  logic [14:0] mem_addr_o;
  logic [47:0] mem_wdata_o;
  logic [5:0]  mem_be_o;
  logic [8:0]  page_index_o;
  logic        page_fault_o, write_error_o;

  besm6_mem_controller dut (
    .clk(clk), .rst(rst), .clear_i(1'b0),
    .data_req_i(data_req_i), .data_write_i(data_write_i),
    .data_addr_i(data_addr_i), .data_wdata_i(data_wdata_i),
    .data_be_i(data_be_i), .data_size_i(data_size_i),
    .data_ready_o(data_ready_o), .data_rdata_o(data_rdata_o),
    .data_error_o(data_error_o),
    .fetch_req_i(fetch_req_i), .fetch_addr_i(fetch_addr_i),
    .fetch_ready_o(fetch_ready_o), .fetch_rdata_o(fetch_rdata_o),
    .fetch_error_o(fetch_error_o),
    .mem_req_o(mem_req_o), .mem_write_o(mem_write_o),
    .mem_addr_o(mem_addr_o), .mem_wdata_o(mem_wdata_o),
    .mem_be_o(mem_be_o), .mem_ready_i(mem_ready_i),
    .mem_rdata_i(mem_rdata_i), .mem_error_i(mem_error_i),
    .page_write_protect_i(page_write_protect_i),
    .refresh_busy_i(refresh_busy_i),
    .page_index_o(page_index_o),
    .page_fault_o(page_fault_o), .write_error_o(write_error_o)
  );

  // Address/be shadow queue (no data payload).
  logic [2:0]  sh_head;
  logic [3:0]  sh_count;
  logic [14:0] sh_addr [0:QD-1];
  logic [5:0]  sh_be   [0:QD-1];

  logic [3:0]  tail_sum;
  logic [2:0]  sh_tail;
  assign tail_sum = {1'b0, sh_head} + sh_count;
  assign sh_tail  = tail_sum[2:0];

  logic store_accept, pop;
  assign store_accept = data_ready_o && data_write_i && !data_error_o;
  assign pop          = mem_req_o && mem_write_o && mem_ready_i;

  integer si;
  always_ff @(posedge clk) begin
    if (rst) begin
      sh_head  <= 3'd0;
      sh_count <= 4'd0;
      for (si = 0; si < QD; si = si + 1) begin
        sh_addr[si] <= 15'd0;
        sh_be[si]   <= 6'd0;
      end
    end else begin
      if (store_accept) begin
        sh_addr[sh_tail] <= data_addr_i[14:0];
        sh_be[sh_tail]   <= data_be_i;
      end
      if (pop)
        sh_head <= (sh_head == 3'd7) ? 3'd0 : sh_head + 3'd1;
      case ({store_accept, pop})
        2'b10:   sh_count <= sh_count + 4'd1;
        2'b01:   sh_count <= sh_count - 4'd1;
        default: sh_count <= sh_count;
      endcase
    end
  end

  // Master-contract assumptions.
  always_ff @(posedge clk) begin
    if (!rst && past_valid) begin
      if ($past(fetch_req_i) && !$past(fetch_ready_o)) begin
        assume (fetch_req_i);
        assume (fetch_addr_i == $past(fetch_addr_i));
      end
      if ($past(data_req_i) && !$past(data_ready_o)) begin
        assume (data_req_i);
        assume (data_write_i == $past(data_write_i));
        assume (data_addr_i  == $past(data_addr_i));
        assume (data_wdata_i == $past(data_wdata_i));
        assume (data_be_i    == $past(data_be_i));
        assume (data_size_i  == $past(data_size_i));
      end
    end
  end

  // Optional reduced-alphabet environment abstraction.  It confines the data
  // and fetch addresses to eight distinct values (address bits 14:3 zero) and
  // the byte enables to four values, while leaving the queue full/order
  // behaviour, forwarding, wrap-around and the store/drain race intact.  This
  // is an environment restriction, not a design change; the mixed BMC task
  // still exercises the unrestricted 24-bit address space.
`ifdef MEM_QUEUE_REDUCED_ENV
  always_ff @(posedge clk) begin
    if (!rst) begin
      assume (data_addr_i[23:3]  == 21'd0);
      assume (fetch_addr_i[23:3] == 21'd0);
      assume (data_be_i[5:2]     == 4'd0);
    end
  end
`endif

  always_ff @(posedge clk) begin
    if (!rst) begin
`ifdef MEM_QUEUE_ON_INV
  `define MEM_QUEUE_INV_CHK assert
`endif
`ifdef MEM_QUEUE_ASSUME_INV
  `define MEM_QUEUE_INV_CHK assume
`endif
`ifdef MEM_QUEUE_INV_CHK
      // White-box refinement invariants: the shadow pointers and slot contents
      // track the DUT queue exactly.  They are asserted in the *_inv_pdr task
      // (proven from reset) and assumed in the *_prove_pdr task, which is a
      // sound assume-guarantee composition rather than a weakening of the
      // queue-order property.
      `MEM_QUEUE_INV_CHK (sh_count == dut.count);
      `MEM_QUEUE_INV_CHK (sh_head  == dut.head);
      // Explicit per-slot compares: Yosys read_verilog does not resolve
      // hierarchical references, so the invariant tasks use read_slang.
      `MEM_QUEUE_INV_CHK (sh_addr[0] == dut.q_addr[0]);
      `MEM_QUEUE_INV_CHK (sh_be[0]   == dut.q_be[0]);
      `MEM_QUEUE_INV_CHK (sh_addr[1] == dut.q_addr[1]);
      `MEM_QUEUE_INV_CHK (sh_be[1]   == dut.q_be[1]);
      `MEM_QUEUE_INV_CHK (sh_addr[2] == dut.q_addr[2]);
      `MEM_QUEUE_INV_CHK (sh_be[2]   == dut.q_be[2]);
      `MEM_QUEUE_INV_CHK (sh_addr[3] == dut.q_addr[3]);
      `MEM_QUEUE_INV_CHK (sh_be[3]   == dut.q_be[3]);
      `MEM_QUEUE_INV_CHK (sh_addr[4] == dut.q_addr[4]);
      `MEM_QUEUE_INV_CHK (sh_be[4]   == dut.q_be[4]);
      `MEM_QUEUE_INV_CHK (sh_addr[5] == dut.q_addr[5]);
      `MEM_QUEUE_INV_CHK (sh_be[5]   == dut.q_be[5]);
      `MEM_QUEUE_INV_CHK (sh_addr[6] == dut.q_addr[6]);
      `MEM_QUEUE_INV_CHK (sh_be[6]   == dut.q_be[6]);
      `MEM_QUEUE_INV_CHK (sh_addr[7] == dut.q_addr[7]);
      `MEM_QUEUE_INV_CHK (sh_be[7]   == dut.q_be[7]);
  `undef MEM_QUEUE_INV_CHK
`endif

`ifdef MEM_QUEUE_ON_OCC
      assert (sh_count <= 4'd8);
      if (store_accept)
        assert (sh_count < 4'd8);
`endif

`ifdef MEM_QUEUE_ON_PROTO
      assert (!mem_write_o || mem_req_o);
      assert (!data_error_o || data_ready_o);
      assert (!fetch_error_o || fetch_ready_o);
      assert (!data_ready_o  || data_req_i);
      assert (!fetch_ready_o || fetch_req_i);

      if (past_valid && $past(mem_req_o && mem_ready_i))
        assert (!mem_req_o);

      if (past_valid && $past(mem_req_o) && !$past(mem_ready_i)) begin
        assert (mem_req_o);
        assert (mem_write_o == $past(mem_write_o));
        assert (mem_addr_o  == $past(mem_addr_o));
        assert (mem_wdata_o == $past(mem_wdata_o));
        assert (mem_be_o    == $past(mem_be_o));
      end
`endif

`ifdef MEM_QUEUE_ON_ORDER
      // FIFO order: at every drain the SRAM port must present the address and
      // byte-enable of the oldest accepted store (the shadow FIFO head).
      if (pop) begin
        assert (sh_count != 4'd0);
        assert (mem_addr_o == sh_addr[sh_head]);
        assert (mem_be_o   == sh_be[sh_head]);
      end
`endif

`ifdef MEM_QUEUE_ON_HOOK
      if (data_error_o && data_write_i) begin
        assert (data_req_i && page_write_protect_i);
        assert (data_addr_i[23:15] != 9'd0);
        assert (!store_accept);
      end

      if (past_valid && $past(data_ready_o && data_write_i && data_error_o))
        assert (page_fault_o);
      if (past_valid && $past(mem_req_o && mem_write_o && mem_ready_i &&
                              mem_error_i))
        assert (write_error_o);
      if (past_valid && $past(refresh_busy_i && !mem_req_o))
        assert (!mem_req_o);
`endif
    end

`ifdef MEM_QUEUE_ON_COVERS
    cover (store_accept);
    cover (store_accept && pop);
    cover (pop);
    cover (sh_count == 4'd8);
    cover (sh_count == 4'd8 && data_req_i && data_write_i);
    cover (data_ready_o && !data_write_i);
    cover (fetch_ready_o);
    cover (data_ready_o && data_write_i && !data_error_o);
    cover (data_error_o && data_write_i);
    cover (page_fault_o);
    cover (write_error_o);
    cover (refresh_busy_i && !mem_req_o);
    cover (mem_req_o && !mem_ready_i);
`endif
  end
endmodule

`endif  // BESM6_MEM_CONTROLLER_QUEUE_FV_TOP_SV
`default_nettype wire
