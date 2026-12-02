// Formal wrapper for the extracode dispatch boundary used by besm6_xc_wrapper.
//
// besm6_xc_wrapper is a very large service container, but every extracode is
// first classified by the small besm6_service_dispatch / besm6_supervisor
// seam.  This harness instantiates exactly that seam and proves the routing
// contract at the wrapper boundary:
//
//   * at most one of vector/service/trap is asserted for a request;
//   * opcode > 79 always traps (never a vector or service);
//   * *20/*21 and CPU-marked supervisor transfers use the fixed guest vectors
//     in either profile;
//   * native profile uses 0x140+opcode;
//   * hosted profile selects a service only when its bitmap bit is set, and
//     otherwise traps (no silent success);
//   * trap requests enter the fault log once, with code 2 (service absent) or
//     3 (unknown opcode), and the 4-entry log reports overflow;
//   * supervisor entry saves the incoming privilege bit and sets privileged_o;
//     supervisor_ret restores it.
//
// clear_i is tied low (fault-log clear semantics are out of scope).  The
// profile/bitmap reset values are free, so the routing properties are checked
// for arbitrary CSR configuration; the CSR write ports are also free.
`default_nettype none
`ifndef BESM6_XC_DISPATCH_FV_TOP_SV
`define BESM6_XC_DISPATCH_FV_TOP_SV

module besm6_xc_dispatch_fv_top (
  input logic        clk,

  // Free CSR configuration and reset values.
  input logic        hosted_init_i,
  input logic [79:0] present_init_i,
  input logic        profile_hosted_i,
  input logic        profile_we_i,
  input logic [79:0] service_present_i,
  input logic        service_present_we_i,

  // Free request / privilege stimulus.
  input logic        supervisor_ret_i,
  input logic        xc_req_i,
  input logic [6:0]  xc_opcode_i,
  input logic        xc_supervisor_i,
  input logic        xc_privileged_i
);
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

  logic        profile_hosted_o;
  logic [79:0] service_present_o;
  logic        privileged_o, saved_privileged_o;
  logic        xc_vector_valid_o;
  logic [8:0]  xc_vector_o;
  logic        service_select_o;
  logic        xc_trap_o;
  logic [2:0]  fault_count_o;
  logic        fault_overflow_o;
  logic [3:0]  fault_last_code_o;

  besm6_service_dispatch u_dispatch (
    .clk(clk), .rst(rst), .clear_i(1'b0),
    .profile_hosted_i(profile_hosted_i),
    .profile_we_i(profile_we_i),
    .profile_hosted_rst_i(hosted_init_i),
    .profile_hosted_o(profile_hosted_o),
    .service_present_i(service_present_i),
    .service_present_we_i(service_present_we_i),
    .service_present_rst_i(present_init_i),
    .service_present_o(service_present_o),
    .supervisor_ret_i(supervisor_ret_i),
    .privileged_o(privileged_o),
    .saved_privileged_o(saved_privileged_o),
    .xc_req_i(xc_req_i),
    .xc_opcode_i(xc_opcode_i),
    .xc_supervisor_i(xc_supervisor_i),
    .xc_privileged_i(xc_privileged_i),
    .xc_vector_valid_o(xc_vector_valid_o),
    .xc_vector_o(xc_vector_o),
    .service_select_o(service_select_o),
    .xc_trap_o(xc_trap_o),
    .fault_count_o(fault_count_o),
    .fault_overflow_o(fault_overflow_o),
    .fault_last_code_o(fault_last_code_o)
  );

  // Mirror of the dispatcher's request-edge latch, used only for checking the
  // one-log-entry-per-request rule.
  logic xc_req_seen;
  always_ff @(posedge clk) begin
    if (rst)
      xc_req_seen <= 1'b0;
    else
      xc_req_seen <= xc_req_i;
  end
  logic xc_accept;
  assign xc_accept = xc_req_i && !xc_req_seen;

  // Independent expected-vector model.
  logic is20, is21, op_valid;
  logic [8:0] expected_vector;
  assign is20 = (xc_opcode_i == 7'd64);
  assign is21 = (xc_opcode_i == 7'd65);
  assign op_valid = (xc_opcode_i <= 7'd79);
  assign expected_vector = is20 ? 9'h170 :
                           is21 ? 9'h171 :
                                  9'h140 + {2'b00, xc_opcode_i};

  // ---------------------------------------------------------------------
  // Routing properties.
  // ---------------------------------------------------------------------
  always_ff @(posedge clk) begin
    if (rst) begin
    end else begin
      // Exactly one route while a request is asserted (or none when the
      // request is low; the dispatcher drives all outputs low then).
      assert (({2'd0, xc_vector_valid_o} + {2'd0, service_select_o} +
               {2'd0, xc_trap_o}) <= 9'd1);
      assert (!xc_vector_valid_o || xc_req_i);
      assert (!service_select_o || xc_req_i);
      assert (!xc_trap_o || xc_req_i);
      assert (xc_vector_valid_o || (xc_vector_o == 9'd0));

      if (xc_req_i) begin
        if (!op_valid) begin
          assert (xc_trap_o && !xc_vector_valid_o && !service_select_o);
        end else if (xc_supervisor_i || is20 || is21) begin
          assert (xc_vector_valid_o && !service_select_o && !xc_trap_o);
          assert (xc_vector_o == expected_vector);
        end else if (!profile_hosted_o) begin
          assert (xc_vector_valid_o && !service_select_o && !xc_trap_o);
          assert (xc_vector_o == expected_vector);
        end else if (service_present_o[xc_opcode_i]) begin
          assert (service_select_o && !xc_vector_valid_o && !xc_trap_o);
        end else begin
          assert (xc_trap_o && !xc_vector_valid_o && !service_select_o);
        end
      end

      if (past_valid) begin
        // CSR write behavior.
        if ($past(profile_we_i))
          assert (profile_hosted_o == $past(profile_hosted_i));
        else
          assert (profile_hosted_o == $past(profile_hosted_o));
        if ($past(service_present_we_i))
          assert (service_present_o == $past(service_present_i));
        else
          assert (service_present_o == $past(service_present_o));

        // One fault-log entry per accepted trap request.
        if ($past(xc_accept && xc_trap_o)) begin
          assert (fault_last_code_o ==
                  ($past(xc_opcode_i) <= 7'd79 ? 4'h2 : 4'h3));
          if ($past(fault_count_o) < 3'd4)
            assert (fault_count_o == $past(fault_count_o) + 3'd1);
          else
            assert ((fault_count_o == 3'd4) && fault_overflow_o);
        end else begin
          assert (fault_count_o == $past(fault_count_o));
          assert (fault_last_code_o == $past(fault_last_code_o));
        end
        assert (fault_count_o <= 3'd4);
        if ($past(fault_overflow_o))
          assert (fault_overflow_o);

        // Supervisor entry / return privilege rule.  Entry wins over a
        // same-cycle return.
        if ($past(xc_accept)) begin
          assert (privileged_o);
          assert (saved_privileged_o == $past(xc_privileged_i));
        end else if ($past(supervisor_ret_i)) begin
          assert (privileged_o == $past(saved_privileged_o));
        end
      end
    end

    // Covers.
    cover (xc_req_i && xc_vector_valid_o && !profile_hosted_o);
    cover (xc_req_i && service_select_o);
    cover (xc_req_i && xc_trap_o && !op_valid);
    cover (xc_req_i && xc_trap_o && op_valid);
    cover (xc_req_i && is20 && xc_vector_valid_o && (xc_vector_o == 9'h170));
    cover (xc_req_i && is21 && xc_vector_valid_o && (xc_vector_o == 9'h171));
    cover (xc_req_i && xc_supervisor_i && xc_vector_valid_o);
    cover (profile_we_i && !profile_hosted_i);
    cover (service_present_we_i);
    cover (fault_count_o == 3'd4);
    cover (fault_overflow_o);
    cover (privileged_o);
    cover (privileged_o && !saved_privileged_o);
  end
endmodule

`endif  // BESM6_XC_DISPATCH_FV_TOP_SV
`default_nettype wire
