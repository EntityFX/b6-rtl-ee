// Formal-only copy of the bus flow-control properties from
// sv/tb/besm6_flow_sva.sv (module besm6_bus_flow_sva).
//
// WHY THIS FILE EXISTS
// --------------------
// The OSS CAD Suite used here (Yosys 0.71 / SBY 0.71) does not parse
// concurrent SVA `property` declarations in either the native Verilog
// frontend or the slang frontend, and sv2v 0.0.13 silently drops
// `assert property`.  This file therefore restates the *same* properties as
// clocked immediate assertions/assumes/covers that Yosys can lower to
// $check/$assert cells.  The checked-in sv/tb/besm6_flow_sva.sv is NOT
// modified; this is a formal-specific copy.
//
// Semantics notes:
//   * `disable iff (rst)` becomes an outer `if (!rst)` gate.  In this
//     harness rst is only asserted during the initial reset window, so a
//     property can never start before reset and be stranded by a later rst.
//   * `|=> q` becomes `if ($past(antecedent)) assert (q)`, gated by
//     past_valid, exactly one cycle later.
//   * `$onehot0(x)` is written as an explicit sum <= 1 (Yosys does not
//     reliably support $onehot0 in this frontend).
//   * done_q mirrors the latch used by the original SVA checker and is
//     registered with the same priority (ready > held req > clear).
`default_nettype none
`ifndef BESM6_BUS_FLOW_FV_SV
`define BESM6_BUS_FLOW_FV_SV

module besm6_bus_flow_fv (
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
  logic       past_valid;
  logic [3:0] done_q;
  logic [2:0] ready_count;
  logic       any_ready;

  assign ready_count = {2'd0, refresh_ack_i} + {2'd0, fetch_ready_i} +
                       {2'd0, data_ready_i}    + {2'd0, service_ready_i};
  assign any_ready   = (ready_count != 3'd0);

  // Same duplicate-completion mirror as the checked-in SVA checker.
  // (Synchronous reset here: rst is held for the initial window, and Yosys
  // async2sync cannot attach the harness's non-constant rst to the $past
  // helper flops that the -formal frontend creates.)
  always_ff @(posedge clk) begin
    if (rst) begin
      past_valid <= 1'b0;
      done_q     <= 4'd0;
    end else begin
      past_valid <= 1'b1;
      done_q[0] <= refresh_ack_i ? 1'b1 : (refresh_req_i ? done_q[0] : 1'b0);
      done_q[1] <= fetch_ready_i ? 1'b1 : (fetch_req_i ? done_q[1] : 1'b0);
      done_q[2] <= data_ready_i  ? 1'b1 : (data_req_i  ? done_q[2] : 1'b0);
      done_q[3] <= service_ready_i ? 1'b1 :
                   (service_req_i ? done_q[3] : 1'b0);

      if (past_valid) begin
        // p_mc_req_hold: slave request holds until ready.
        if ($past(mc_req_i) && !$past(mc_ready_i))
          assert (mc_req_i);

        // p_mc_payload_stable: slave payload frozen until ready.
        if ($past(mc_req_i) && !$past(mc_ready_i))
          assert (mc_write_i == $past(mc_write_i) &&
                  mc_addr_i  == $past(mc_addr_i)  &&
                  mc_wdata_i == $past(mc_wdata_i) &&
                  mc_be_i    == $past(mc_be_i)    &&
                  mc_size_i  == $past(mc_size_i)  &&
                  mc_src_i   == $past(mc_src_i));

        // p_one_completion.
        assert (ready_count <= 3'd1);

        // p_completion_needs_txn.
        assert (!any_ready || (mc_req_i && mc_ready_i));

        // p_fetch_src / p_data_src / p_service_src / p_refresh_src.
        assert (!fetch_ready_i   || (mc_src_i == 2'd1));
        assert (!data_ready_i    || (mc_src_i == 2'd2));
        assert (!service_ready_i || (mc_src_i == 2'd3));
        assert (!refresh_ack_i   || (mc_src_i == 2'd0));

        // p_error_with_ready.
        assert (!fetch_error_i   || fetch_ready_i);
        assert (!data_error_i    || data_ready_i);
        assert (!service_error_i || service_ready_i);

        // p_no_double_completion.
        assert (!fetch_ready_i   || !done_q[1]);
        assert (!data_ready_i    || !done_q[2]);
        assert (!service_ready_i || !done_q[3]);
        assert (!refresh_ack_i   || !done_q[0]);

        // p_no_reissue_selected / _data / _service.
        assert (!(fetch_req_i   && done_q[1]) || !fetch_ready_i);
        assert (!(data_req_i    && done_q[2]) || !data_ready_i);
        assert (!(service_req_i && done_q[3]) || !service_ready_i);
      end

      // Cover intent copied from the checked-in SVA file.
      cover ((fetch_req_i ^ data_req_i ^ service_req_i ^ refresh_req_i) &&
             !(fetch_req_i && data_req_i) &&
             !(fetch_req_i && service_req_i) &&
             !(data_req_i && service_req_i));
      cover ((fetch_req_i && data_req_i) ||
             (fetch_req_i && service_req_i) ||
             (data_req_i && service_req_i));
      cover (mc_req_i && !mc_ready_i);
      cover (mc_req_i && !mc_ready_i && $past(mc_req_i && !mc_ready_i));
      cover (fetch_req_i && !$past(fetch_req_i) &&
             data_req_i  && !$past(data_req_i));
      cover (refresh_ack_i);

      // Additional ownership/coverage bins (not in the checked-in SVA).
      cover (fetch_ready_i);
      cover (data_ready_i);
      cover (service_ready_i);
      cover (fetch_ready_i && data_req_i && !data_ready_i);
      cover (data_ready_i && service_req_i);
    end
  end
endmodule

`endif  // BESM6_BUS_FLOW_FV_SV
`default_nettype wire
