// Test-only SystemVerilog Assertions for the bus/arbiter flow-control
// interfaces.  This file is NOT part of the synthesizable RTL.
//
// Icarus Verilog 12 (the simulator used by the checked-in smoke tests) does
// not parse concurrent assertions, so everything is guarded by
// BESM6_FLOW_SVA.  The Icarus runtime invariants live in
// tb_besm6_flow_control.sv (clocked procedural checks with the same intent).
// A formal/Verilator run can enable this file to exercise the properties
// directly:
//
//   iverilog -g2012 -DBESM6_FLOW_SVA ...   (preprocess check only)
//   formal tool or Verilator --assert ...
//
// The properties are observers: they have no outputs and never drive the DUT.
// Bind or instantiate them next to the real block.  The no-double-completion
// checks use a small completion latch whose sampled value is one cycle behind,
// matching the RTL's "block until req drops" contract.
`ifndef BESM6_FLOW_SVA_SV
`define BESM6_FLOW_SVA_SV

`ifdef BESM6_FLOW_SVA

// ---------------------------------------------------------------------------
// bus: single outstanding, stable slave payload, one ready per transaction,
// owner/src consistency, no double completion, error only with ready.
// ---------------------------------------------------------------------------
module besm6_bus_flow_sva (
  input logic        clk,
  input logic        rst,

  input logic        refresh_req_i,
  input logic        refresh_ack_i,

  input logic        fetch_req_i,
  input logic        fetch_ready_i,
  input logic        fetch_error_i,
  input logic        data_req_i,
  input logic        data_ready_i,
  input logic        data_error_i,
  input logic        service_req_i,
  input logic        service_ready_i,
  input logic        service_error_i,

  input logic        mc_req_i,
  input logic        mc_write_i,
  input logic [23:0] mc_addr_i,
  input logic [47:0] mc_wdata_i,
  input logic [5:0]  mc_be_i,
  input logic [1:0]  mc_size_i,
  input logic [1:0]  mc_src_i,
  input logic        mc_ready_i,
  input logic        mc_error_i
);
  logic [3:0] done_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      done_q <= 4'd0;
    end else begin
      done_q[0] <= refresh_ack_i ? 1'b1 : (refresh_req_i ? done_q[0] : 1'b0);
      done_q[1] <= fetch_ready_i ? 1'b1 : (fetch_req_i ? done_q[1] : 1'b0);
      done_q[2] <= data_ready_i  ? 1'b1 : (data_req_i  ? done_q[2] : 1'b0);
      done_q[3] <= service_ready_i ? 1'b1 :
                   (service_req_i ? done_q[3] : 1'b0);
    end
  end

  // One transaction outstanding and the slave payload is frozen until ready.
  property p_mc_req_hold;
    @(posedge clk) disable iff (rst) (mc_req_i && !mc_ready_i) |=> mc_req_i;
  endproperty

  property p_mc_payload_stable;
    @(posedge clk) disable iff (rst)
      (mc_req_i && !mc_ready_i) |=>
      (mc_write_i == $past(mc_write_i) &&
       mc_addr_i  == $past(mc_addr_i)  &&
       mc_wdata_i == $past(mc_wdata_i) &&
       mc_be_i    == $past(mc_be_i)    &&
       mc_size_i  == $past(mc_size_i)  &&
       mc_src_i   == $past(mc_src_i));
  endproperty

  // Exactly one completion and only while the slave transaction is active.
  property p_one_completion;
    @(posedge clk) disable iff (rst)
      $onehot0({refresh_ack_i, fetch_ready_i, data_ready_i, service_ready_i});
  endproperty

  property p_completion_needs_txn;
    @(posedge clk) disable iff (rst)
      (refresh_ack_i || fetch_ready_i || data_ready_i || service_ready_i)
      |-> (mc_req_i && mc_ready_i);
  endproperty

  property p_fetch_src;
    @(posedge clk) disable iff (rst) fetch_ready_i |-> (mc_src_i == 2'd1);
  endproperty

  property p_data_src;
    @(posedge clk) disable iff (rst) data_ready_i |-> (mc_src_i == 2'd2);
  endproperty

  property p_service_src;
    @(posedge clk) disable iff (rst) service_ready_i |-> (mc_src_i == 2'd3);
  endproperty

  property p_refresh_src;
    @(posedge clk) disable iff (rst) refresh_ack_i |-> (mc_src_i == 2'd0);
  endproperty

  property p_error_with_ready;
    @(posedge clk) disable iff (rst)
      (fetch_error_i |-> fetch_ready_i) and
      (data_error_i  |-> data_ready_i)  and
      (service_error_i |-> service_ready_i);
  endproperty

  // No second completion for a held request (blocked until req drops).
  property p_no_double_completion;
    @(posedge clk) disable iff (rst)
      (fetch_ready_i   |-> !done_q[1]) and
      (data_ready_i    |-> !done_q[2]) and
      (service_ready_i |-> !done_q[3]) and
      (refresh_ack_i   |-> !done_q[0]);
  endproperty

  // A blocked master is not selected again while its request stays asserted.
  property p_no_reissue_selected;
    @(posedge clk) disable iff (rst)
      (fetch_req_i && done_q[1])   |-> !fetch_ready_i;
  endproperty

  property p_no_reissue_data;
    @(posedge clk) disable iff (rst)
      (data_req_i && done_q[2])    |-> !data_ready_i;
  endproperty

  property p_no_reissue_service;
    @(posedge clk) disable iff (rst)
      (service_req_i && done_q[3]) |-> !service_ready_i;
  endproperty

  // Functional coverage intent (kept next to the assertions).
  c_single_req: cover property (@(posedge clk) disable iff (rst)
    (fetch_req_i ^ data_req_i ^ service_req_i ^ refresh_req_i) &&
    !(fetch_req_i && data_req_i) && !(fetch_req_i && service_req_i) &&
    !(data_req_i && service_req_i));

  c_multi_req: cover property (@(posedge clk) disable iff (rst)
    (fetch_req_i && data_req_i) || (fetch_req_i && service_req_i) ||
    (data_req_i && service_req_i));

  c_stall: cover property (@(posedge clk) disable iff (rst)
    mc_req_i && !mc_ready_i);

  c_backpressure: cover property (@(posedge clk) disable iff (rst)
    mc_req_i && !mc_ready_i && $past(mc_req_i && !mc_ready_i));

  c_simultaneous_rw: cover property (@(posedge clk) disable iff (rst)
    fetch_req_i && !$past(fetch_req_i) && data_req_i && !$past(data_req_i));

  c_refresh: cover property (@(posedge clk) disable iff (rst) refresh_ack_i);

  assert property (p_mc_req_hold);
  assert property (p_mc_payload_stable);
  assert property (p_one_completion);
  assert property (p_completion_needs_txn);
  assert property (p_fetch_src);
  assert property (p_data_src);
  assert property (p_service_src);
  assert property (p_refresh_src);
  assert property (p_error_with_ready);
  assert property (p_no_double_completion);
  assert property (p_no_reissue_selected);
  assert property (p_no_reissue_data);
  assert property (p_no_reissue_service);
endmodule

// ---------------------------------------------------------------------------
// service arbiter: single outstanding, stable slave payload and owner,
// one-hot grant, owner follows grant, boot exclusivity, no double completion,
// and blocked latch after a held completion.
// ---------------------------------------------------------------------------
module besm6_service_arbiter_flow_sva (
  input logic        clk,
  input logic        rst,

  input logic        boot_active_i,
  input logic        m_boot_req_i,
  input logic        m_boot_ready_i,
  input logic        m_wrap_req_i,
  input logic        m_wrap_ready_i,
  input logic        m_ext_req_i,
  input logic        m_ext_ready_i,

  input logic        s_req_o,
  input logic        s_write_o,
  input logic [23:0] s_addr_o,
  input logic [47:0] s_wdata_o,
  input logic [5:0]  s_be_o,
  input logic [1:0]  s_size_o,
  input logic        s_ready_i,

  input logic [1:0]  owner_o,
  input logic [2:0]  grant_o,
  input logic        busy_o,
  input logic        complete_o,
  input logic [2:0]  blocked_o
);
  logic [2:0] done_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      done_q <= 3'd0;
    end else begin
      done_q[0] <= m_boot_ready_i ? 1'b1 : (m_boot_req_i ? done_q[0] : 1'b0);
      done_q[1] <= m_wrap_ready_i ? 1'b1 : (m_wrap_req_i ? done_q[1] : 1'b0);
      done_q[2] <= m_ext_ready_i  ? 1'b1 : (m_ext_req_i  ? done_q[2] : 1'b0);
    end
  end

  property p_s_req_hold;
    @(posedge clk) disable iff (rst) (s_req_o && !s_ready_i) |=> s_req_o;
  endproperty

  property p_s_payload_stable;
    @(posedge clk) disable iff (rst)
      (s_req_o && !s_ready_i) |=>
      (s_write_o == $past(s_write_o) &&
       s_addr_o  == $past(s_addr_o)  &&
       s_wdata_o == $past(s_wdata_o) &&
       s_be_o    == $past(s_be_o)    &&
       s_size_o  == $past(s_size_o)  &&
       owner_o   == $past(owner_o));
  endproperty

  property p_one_completion;
    @(posedge clk) disable iff (rst)
      $onehot0({m_boot_ready_i, m_wrap_ready_i, m_ext_ready_i});
  endproperty

  property p_completion_needs_txn;
    @(posedge clk) disable iff (rst)
      (m_boot_ready_i || m_wrap_ready_i || m_ext_ready_i)
      |-> (s_req_o && s_ready_i);
  endproperty

  property p_grant_onehot;
    @(posedge clk) disable iff (rst) $onehot0(grant_o);
  endproperty

  property p_owner_follows_grant;
    @(posedge clk) disable iff (rst)
      (grant_o == 3'b001 |=> owner_o == 2'd1) and
      (grant_o == 3'b010 |=> owner_o == 2'd2) and
      (grant_o == 3'b100 |=> owner_o == 2'd3);
  endproperty

  // New grants during boot ownership are boot-only.  An already-active
  // transaction may still complete; the TB/formal environment must not raise
  // boot_active_i in the middle of such a transaction.
  property p_boot_exclusive_grant;
    @(posedge clk) disable iff (rst)
      boot_active_i |-> (grant_o == 3'b000 || grant_o == 3'b001);
  endproperty

  property p_busy_matches_req;
    @(posedge clk) disable iff (rst) busy_o == s_req_o;
  endproperty

  property p_complete_matches_slave;
    @(posedge clk) disable iff (rst)
      complete_o == (s_req_o && s_ready_i);
  endproperty

  property p_owner_valid_while_busy;
    @(posedge clk) disable iff (rst) busy_o |-> (owner_o != 2'd0);
  endproperty

  property p_no_double_completion;
    @(posedge clk) disable iff (rst)
      (m_boot_ready_i |-> !done_q[0]) and
      (m_wrap_ready_i |-> !done_q[1]) and
      (m_ext_ready_i  |-> !done_q[2]);
  endproperty

  // A held completed request must show the matching blocked bit.
  property p_blocked_after_ready;
    @(posedge clk) disable iff (rst)
      (m_boot_ready_i |=> (!m_boot_req_i || blocked_o[0])) and
      (m_wrap_ready_i |=> (!m_wrap_req_i || blocked_o[1])) and
      (m_ext_ready_i  |=> (!m_ext_req_i  || blocked_o[2]));
  endproperty

  c_single_req: cover property (@(posedge clk) disable iff (rst)
    (m_boot_req_i ^ m_wrap_req_i ^ m_ext_req_i) &&
    !(m_boot_req_i && m_wrap_req_i) && !(m_boot_req_i && m_ext_req_i) &&
    !(m_wrap_req_i && m_ext_req_i));

  c_multi_req: cover property (@(posedge clk) disable iff (rst)
    (m_wrap_req_i && m_ext_req_i) || (m_boot_req_i && m_wrap_req_i) ||
    (m_boot_req_i && m_ext_req_i));

  c_stall: cover property (@(posedge clk) disable iff (rst)
    s_req_o && !s_ready_i);

  c_backpressure: cover property (@(posedge clk) disable iff (rst)
    s_req_o && !s_ready_i && $past(s_req_o && !s_ready_i));

  c_boot_exclusive: cover property (@(posedge clk) disable iff (rst)
    boot_active_i && busy_o && owner_o == 2'd1);

  c_simultaneous_rw: cover property (@(posedge clk) disable iff (rst)
    m_wrap_req_i && !$past(m_wrap_req_i) &&
    m_ext_req_i && !$past(m_ext_req_i));

  assert property (p_s_req_hold);
  assert property (p_s_payload_stable);
  assert property (p_one_completion);
  assert property (p_completion_needs_txn);
  assert property (p_grant_onehot);
  assert property (p_owner_follows_grant);
  assert property (p_boot_exclusive_grant);
  assert property (p_busy_matches_req);
  assert property (p_complete_matches_slave);
  assert property (p_owner_valid_while_busy);
  assert property (p_no_double_completion);
  assert property (p_blocked_after_ready);
endmodule

`endif  // BESM6_FLOW_SVA
`endif  // BESM6_FLOW_SVA_SV
