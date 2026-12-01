// Formal-only copy of the service-arbiter flow-control properties from
// sv/tb/besm6_flow_sva.sv (module besm6_service_arbiter_flow_sva).
//
// Same translation rules as synth/formal/besm6_bus_flow_fv.sv:
// concurrent `property` + `|=>` statements are restated as clocked immediate
// assertions gated by past_valid, because the available Yosys/SBY 0.71
// frontends do not parse concurrent SVA.  The checked-in SVA file is not
// modified.
`default_nettype none
`ifndef BESM6_SERVICE_ARBITER_FLOW_FV_SV
`define BESM6_SERVICE_ARBITER_FLOW_FV_SV

module besm6_service_arbiter_flow_fv (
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
  logic       past_valid;
  logic [2:0] done_q;
  logic [2:0] ready_count;
  logic       any_ready;

  assign ready_count = {2'd0, m_boot_ready_i} + {2'd0, m_wrap_ready_i} +
                       {2'd0, m_ext_ready_i};
  assign any_ready   = (ready_count != 3'd0);

  // Same duplicate-completion mirror as the checked-in SVA checker.
  // (Synchronous reset here: rst is held for the initial window, and Yosys
  // async2sync cannot attach the harness's non-constant rst to the $past
  // helper flops that the -formal frontend creates.)
  always_ff @(posedge clk) begin
    if (rst) begin
      past_valid <= 1'b0;
      done_q     <= 3'd0;
    end else begin
      past_valid <= 1'b1;
      done_q[0] <= m_boot_ready_i ? 1'b1 : (m_boot_req_i ? done_q[0] : 1'b0);
      done_q[1] <= m_wrap_ready_i ? 1'b1 : (m_wrap_req_i ? done_q[1] : 1'b0);
      done_q[2] <= m_ext_ready_i  ? 1'b1 : (m_ext_req_i  ? done_q[2] : 1'b0);

      if (past_valid) begin
        // p_s_req_hold.
        if ($past(s_req_o) && !$past(s_ready_i))
          assert (s_req_o);

        // p_s_payload_stable (payload and owner).
        if ($past(s_req_o) && !$past(s_ready_i))
          assert (s_write_o == $past(s_write_o) &&
                  s_addr_o  == $past(s_addr_o)  &&
                  s_wdata_o == $past(s_wdata_o) &&
                  s_be_o    == $past(s_be_o)    &&
                  s_size_o  == $past(s_size_o)  &&
                  owner_o   == $past(owner_o));

        // p_one_completion.
        assert (ready_count <= 3'd1);

        // p_completion_needs_txn.
        assert (!any_ready || (s_req_o && s_ready_i));

        // p_grant_onehot.
        assert (((grant_o[0] ? 1 : 0) + (grant_o[1] ? 1 : 0) +
                 (grant_o[2] ? 1 : 0)) <= 1);

        // p_owner_follows_grant (consequent one cycle later).
        if ($past(grant_o) == 3'b001) assert (owner_o == 2'd1);
        if ($past(grant_o) == 3'b010) assert (owner_o == 2'd2);
        if ($past(grant_o) == 3'b100) assert (owner_o == 2'd3);

        // p_boot_exclusive_grant.
        assert (!boot_active_i ||
                (grant_o == 3'b000) || (grant_o == 3'b001));

        // p_busy_matches_req / p_complete_matches_slave.
        assert (busy_o == s_req_o);
        assert (complete_o == (s_req_o && s_ready_i));

        // p_owner_valid_while_busy.
        assert (!busy_o || (owner_o != 2'd0));

        // p_no_double_completion.
        assert (!m_boot_ready_i || !done_q[0]);
        assert (!m_wrap_ready_i || !done_q[1]);
        assert (!m_ext_ready_i  || !done_q[2]);

        // p_blocked_after_ready (consequent one cycle later).
        if ($past(m_boot_ready_i)) assert (!m_boot_req_i || blocked_o[0]);
        if ($past(m_wrap_ready_i)) assert (!m_wrap_req_i || blocked_o[1]);
        if ($past(m_ext_ready_i))  assert (!m_ext_req_i  || blocked_o[2]);
      end

      // Cover intent copied from the checked-in SVA file.
      cover ((m_boot_req_i ^ m_wrap_req_i ^ m_ext_req_i) &&
             !(m_boot_req_i && m_wrap_req_i) &&
             !(m_boot_req_i && m_ext_req_i) &&
             !(m_wrap_req_i && m_ext_req_i));
      cover ((m_wrap_req_i && m_ext_req_i) ||
             (m_boot_req_i && m_wrap_req_i) ||
             (m_boot_req_i && m_ext_req_i));
      cover (s_req_o && !s_ready_i);
      cover (s_req_o && !s_ready_i && $past(s_req_o && !s_ready_i));
      cover (boot_active_i && busy_o && (owner_o == 2'd1));
      cover (m_wrap_req_i && !$past(m_wrap_req_i) &&
             m_ext_req_i  && !$past(m_ext_req_i));

      // Additional ownership/coverage bins (not in the checked-in SVA).
      cover (m_boot_ready_i);
      cover (m_wrap_ready_i);
      cover (m_ext_ready_i);
      cover (grant_o == 3'b001);
      cover (grant_o == 3'b010);
      cover (grant_o == 3'b100);
    end
  end
endmodule

`endif  // BESM6_SERVICE_ARBITER_FLOW_FV_SV
`default_nettype wire
