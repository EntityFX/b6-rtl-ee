// Directed formal scenario for besm6_mem_controller data/forwarding paths.
//
// The free-environment queue harness (besm6_mem_controller_queue_fv_top) is
// only bounded because the 8-entry queue with arbitrary addresses/data makes
// BMC/PDR state explosion.  This harness drives a fixed, self-checking
// sequence through the real controller instead, and proves every assertion
// over all reachable states.  All stimulus is generated internally, so the
// checks form one deterministic formal trace; the sequence is:
//
//   t=8..10   post stores A/D1, A/D2, B/D3 while the SRAM is stalled
//   t=13      drain A/D1 (SRAM ready)
//   t=14      read A: must forward the newest A word D2 (not D1)
//   t=15      drain A/D2
//   t=16      read B: must forward D3
//   t=17      drain B/D3
//   t=18..19  read C: must come from SRAM (D4)
//   t=20..21  fetch F: must come from SRAM (D5)
//   t=23..30  fill all 8 queue slots with E0..E7 while stalled
//   t=31      a 9th store must not be accepted (data_ready_o low)
//   t=32..46  drain all 8 in FIFO order and check address/data/be
//
// This is a directed proof, not a replacement for the free-environment queue
// safety proof; together they cover the ordering and payload contracts.
`default_nettype none
`ifndef BESM6_MEM_CONTROLLER_DATA_FV_TOP_SV
`define BESM6_MEM_CONTROLLER_DATA_FV_TOP_SV

module besm6_mem_controller_data_fv_top (
  input logic clk
);
  localparam logic [23:0] ADDR_A = 24'h000010;
  localparam logic [23:0] ADDR_B = 24'h000020;
  localparam logic [23:0] ADDR_C = 24'h000030;
  localparam logic [23:0] ADDR_F = 24'h000040;
  localparam logic [23:0] ADDR_9 = 24'h000999;
  localparam logic [47:0] DATA_D1 = 48'h111111111111;
  localparam logic [47:0] DATA_D2 = 48'h222222222222;
  localparam logic [47:0] DATA_D3 = 48'h333333333333;
  localparam logic [47:0] DATA_D4 = 48'h444444444444;
  localparam logic [47:0] DATA_D5 = 48'h555555555555;
  localparam logic [47:0] FILL_BASE = 48'hE00000000000;

  logic [3:0] reset_cnt;
  logic       rst;

  initial reset_cnt = 4'd0;
  always_ff @(posedge clk) begin
    if (reset_cnt != 4'd7)
      reset_cnt <= reset_cnt + 4'd1;
  end
  assign rst = (reset_cnt != 4'd7);

  logic [6:0] t;
  always_ff @(posedge clk) begin
    if (rst)
      t <= 7'd0;
    else if (t != 7'd60)
      t <= t + 7'd1;
  end

  // Generated stimulus.
  logic        data_req_i, data_write_i;
  logic [23:0] data_addr_i;
  logic [47:0] data_wdata_i;
  logic [5:0]  data_be_i;
  logic [1:0]  data_size_i;
  logic        fetch_req_i;
  logic [23:0] fetch_addr_i;
  logic        mem_ready_i;
  logic [47:0] mem_rdata_i;
  logic        mem_error_i;
  logic        page_write_protect_i, refresh_busy_i;

  always_comb begin
    data_req_i   = 1'b0;
    data_write_i = 1'b0;
    data_addr_i  = 24'd0;
    data_wdata_i = 48'd0;
    data_be_i    = 6'h3F;
    data_size_i  = 2'd0;
    fetch_req_i  = 1'b0;
    fetch_addr_i = 24'd0;
    mem_error_i  = 1'b0;
    page_write_protect_i = 1'b0;
    refresh_busy_i       = 1'b0;

    // SRAM ready only in the read/drain windows; stalled while filling.
    mem_ready_i = ((t >= 7'd13 && t <= 7'd22) || (t >= 7'd32));
    mem_rdata_i = (t == 7'd21) ? DATA_D5 : DATA_D4;

    case (t)
      7'd8:  begin data_req_i = 1; data_write_i = 1; data_addr_i = ADDR_A;
                   data_wdata_i = DATA_D1; end
      7'd9:  begin data_req_i = 1; data_write_i = 1; data_addr_i = ADDR_A;
                   data_wdata_i = DATA_D2; end
      7'd10: begin data_req_i = 1; data_write_i = 1; data_addr_i = ADDR_B;
                   data_wdata_i = DATA_D3; end

      7'd14: begin data_req_i = 1; data_write_i = 0; data_addr_i = ADDR_A; end
      7'd16: begin data_req_i = 1; data_write_i = 0; data_addr_i = ADDR_B; end

      7'd18, 7'd19: begin data_req_i = 1; data_write_i = 0;
                         data_addr_i = ADDR_C; end
      7'd20, 7'd21: begin fetch_req_i = 1; fetch_addr_i = ADDR_F; end

      7'd23, 7'd24, 7'd25, 7'd26, 7'd27, 7'd28, 7'd29, 7'd30: begin
        data_req_i   = 1'b1;
        data_write_i = 1'b1;
        data_addr_i  = 24'h000100 + (t - 7'd23);
        data_wdata_i = FILL_BASE + (t - 7'd23);
      end

      7'd31: begin data_req_i = 1; data_write_i = 1;
                   data_addr_i = ADDR_9; data_wdata_i = 48'hBAD000000000; end
      default: ;
    endcase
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

  // Expected fill word for store slot n (0..7).
  function automatic logic [47:0] fill_word(input logic [6:0] tt);
    fill_word = FILL_BASE + (tt - 7'd23);
  endfunction
  function automatic logic [14:0] fill_addr(input logic [6:0] tt);
    fill_addr = 15'h0100 + (tt - 7'd23);
  endfunction

  always_ff @(posedge clk) begin
    if (rst) begin
    end else begin
      // Port-level invariants that hold for the whole directed run.
      assert (!data_error_o);
      assert (!fetch_error_o);
      assert (!mem_write_o || mem_req_o);
      if ($past(mem_req_o && mem_ready_i))
        assert (!mem_req_o);
      if ($past(mem_req_o) && !$past(mem_ready_i)) begin
        assert (mem_req_o);
        assert (mem_write_o == $past(mem_write_o));
        assert (mem_addr_o  == $past(mem_addr_o));
        assert (mem_wdata_o == $past(mem_wdata_o));
        assert (mem_be_o    == $past(mem_be_o));
      end

      // Initial store acceptance.
      if (t == 7'd8 || t == 7'd9 || t == 7'd10)
        assert (data_ready_o && data_write_i && !data_error_o);

      // Drain A/D1, then forwarded read of newest A/D2.
      if (t == 7'd13)
        assert (mem_req_o && mem_write_o && mem_ready_i &&
                (mem_addr_o == 15'h0010) && (mem_wdata_o == DATA_D1) &&
                (mem_be_o == 6'h3F));
      if (t == 7'd14)
        assert (data_ready_o && !data_write_i && !mem_req_o &&
                (data_rdata_o == DATA_D2));

      // Drain A/D2, then forwarded read of B/D3.
      if (t == 7'd15)
        assert (mem_req_o && mem_write_o && mem_ready_i &&
                (mem_addr_o == 15'h0010) && (mem_wdata_o == DATA_D2));
      if (t == 7'd16)
        assert (data_ready_o && !data_write_i && !mem_req_o &&
                (data_rdata_o == DATA_D3));

      // Drain B/D3.
      if (t == 7'd17)
        assert (mem_req_o && mem_write_o && mem_ready_i &&
                (mem_addr_o == 15'h0020) && (mem_wdata_o == DATA_D3));

      // Load C and fetch F from SRAM.
      if (t == 7'd18)
        assert (!data_ready_o && data_req_i && !data_write_i);
      if (t == 7'd19)
        assert (data_ready_o && mem_req_o && !mem_write_o &&
                (data_rdata_o == DATA_D4));
      if (t == 7'd20)
        assert (!fetch_ready_o && fetch_req_i);
      if (t == 7'd21)
        assert (fetch_ready_o && (fetch_rdata_o == DATA_D5));

      // Eight fill stores are accepted; the ninth is not.
      if (t >= 7'd23 && t <= 7'd30)
        assert (data_ready_o && data_write_i && !data_error_o);
      if (t == 7'd31)
        assert (!data_ready_o && data_write_i);

      // FIFO drain of E0..E7.
      if (t == 7'd32) assert (mem_req_o && mem_write_o &&
        (mem_addr_o == fill_addr(7'd23)) && (mem_wdata_o == fill_word(7'd23)));
      if (t == 7'd34) assert (mem_req_o && mem_write_o &&
        (mem_addr_o == fill_addr(7'd24)) && (mem_wdata_o == fill_word(7'd24)));
      if (t == 7'd36) assert (mem_req_o && mem_write_o &&
        (mem_addr_o == fill_addr(7'd25)) && (mem_wdata_o == fill_word(7'd25)));
      if (t == 7'd38) assert (mem_req_o && mem_write_o &&
        (mem_addr_o == fill_addr(7'd26)) && (mem_wdata_o == fill_word(7'd26)));
      if (t == 7'd40) assert (mem_req_o && mem_write_o &&
        (mem_addr_o == fill_addr(7'd27)) && (mem_wdata_o == fill_word(7'd27)));
      if (t == 7'd42) assert (mem_req_o && mem_write_o &&
        (mem_addr_o == fill_addr(7'd28)) && (mem_wdata_o == fill_word(7'd28)));
      if (t == 7'd44) assert (mem_req_o && mem_write_o &&
        (mem_addr_o == fill_addr(7'd29)) && (mem_wdata_o == fill_word(7'd29)));
      if (t == 7'd46) assert (mem_req_o && mem_write_o &&
        (mem_addr_o == fill_addr(7'd30)) && (mem_wdata_o == fill_word(7'd30)));
      if (t == 7'd47)
        assert (!mem_req_o && !mem_write_o);
    end

    cover (t == 7'd8 && data_ready_o && data_write_i);
    cover (t == 7'd14 && (data_rdata_o == DATA_D2));
    cover (t == 7'd16 && (data_rdata_o == DATA_D3));
    cover (t == 7'd19 && (data_rdata_o == DATA_D4));
    cover (t == 7'd21 && fetch_ready_o);
    cover (t == 7'd31 && !data_ready_o);
    cover (t == 7'd32 && mem_req_o && mem_write_o);
    cover (t == 7'd46 && mem_req_o && mem_write_o);
    cover (t == 7'd47 && !mem_req_o);
    cover (mem_req_o && !mem_ready_i);
  end
endmodule

`endif  // BESM6_MEM_CONTROLLER_DATA_FV_TOP_SV
`default_nettype wire
