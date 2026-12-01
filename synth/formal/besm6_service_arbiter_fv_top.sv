// Minimal formal wrapper for besm6_service_arbiter.
//
// Environment contract:
//   * each master holds its write/addr/wdata/be/size payload stable while its
//     req stays high across a clock edge (one-low-cycle reissue rule, as for
//     the bus harness);
//   * boot_active_i may not change while a multi-cycle service transaction is
//     already active (the checked-in SVA documents that the environment must
//     not raise boot_active_i mid-transaction);
//   * clear_i is tied low: asynchronous clear semantics are out of scope for
//     this proof and are reported as a limitation;
//   * s_ready_i is free (no liveness/fairness assumption).
//
// Reset is generated locally exactly as in the bus wrapper.
`default_nettype none
`ifndef BESM6_SERVICE_ARBITER_FV_TOP_SV
`define BESM6_SERVICE_ARBITER_FV_TOP_SV

module besm6_service_arbiter_fv_top (
  input logic        clk,

  // Boot ownership phase.
  input logic        boot_active_i,

  // Master 0 (cold-boot copy) stimulus.
  input logic        m_boot_req_i,
  input logic        m_boot_write_i,
  input logic [23:0] m_boot_addr_i,
  input logic [47:0] m_boot_wdata_i,
  input logic [5:0]  m_boot_be_i,
  input logic [1:0]  m_boot_size_i,

  // Master 1 (hosted wrapper) stimulus.
  input logic        m_wrap_req_i,
  input logic        m_wrap_write_i,
  input logic [23:0] m_wrap_addr_i,
  input logic [47:0] m_wrap_wdata_i,
  input logic [5:0]  m_wrap_be_i,
  input logic [1:0]  m_wrap_size_i,

  // Master 2 (external DMA) stimulus.
  input logic        m_ext_req_i,
  input logic        m_ext_write_i,
  input logic [23:0] m_ext_addr_i,
  input logic [47:0] m_ext_wdata_i,
  input logic [5:0]  m_ext_be_i,
  input logic [1:0]  m_ext_size_i,

  // Service-bus response stimulus.
  input logic        s_ready_i,
  input logic [47:0] s_rdata_i,
  input logic        s_error_i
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

  // DUT outputs.
  logic        m_boot_ready_o, m_boot_error_o;
  logic [47:0] m_boot_rdata_o;
  logic        m_wrap_ready_o, m_wrap_error_o;
  logic [47:0] m_wrap_rdata_o;
  logic        m_ext_ready_o, m_ext_error_o;
  logic [47:0] m_ext_rdata_o;
  logic        s_req_o, s_write_o;
  logic [23:0] s_addr_o;
  logic [47:0] s_wdata_o;
  logic [5:0]  s_be_o;
  logic [1:0]  s_size_o;
  logic [1:0]  owner_o;
  logic [2:0]  grant_o;
  logic        busy_o, complete_o;
  logic [2:0]  blocked_o;

  besm6_service_arbiter dut (
    .clk(clk), .rst(rst), .clear_i(1'b0),
    .boot_active_i(boot_active_i),
    .m_boot_req_i(m_boot_req_i), .m_boot_write_i(m_boot_write_i),
    .m_boot_addr_i(m_boot_addr_i), .m_boot_wdata_i(m_boot_wdata_i),
    .m_boot_be_i(m_boot_be_i), .m_boot_size_i(m_boot_size_i),
    .m_boot_ready_o(m_boot_ready_o), .m_boot_rdata_o(m_boot_rdata_o),
    .m_boot_error_o(m_boot_error_o),
    .m_wrap_req_i(m_wrap_req_i), .m_wrap_write_i(m_wrap_write_i),
    .m_wrap_addr_i(m_wrap_addr_i), .m_wrap_wdata_i(m_wrap_wdata_i),
    .m_wrap_be_i(m_wrap_be_i), .m_wrap_size_i(m_wrap_size_i),
    .m_wrap_ready_o(m_wrap_ready_o), .m_wrap_rdata_o(m_wrap_rdata_o),
    .m_wrap_error_o(m_wrap_error_o),
    .m_ext_req_i(m_ext_req_i), .m_ext_write_i(m_ext_write_i),
    .m_ext_addr_i(m_ext_addr_i), .m_ext_wdata_i(m_ext_wdata_i),
    .m_ext_be_i(m_ext_be_i), .m_ext_size_i(m_ext_size_i),
    .m_ext_ready_o(m_ext_ready_o), .m_ext_rdata_o(m_ext_rdata_o),
    .m_ext_error_o(m_ext_error_o),
    .s_req_o(s_req_o), .s_write_o(s_write_o), .s_addr_o(s_addr_o),
    .s_wdata_o(s_wdata_o), .s_be_o(s_be_o), .s_size_o(s_size_o),
    .s_ready_i(s_ready_i), .s_rdata_i(s_rdata_i), .s_error_i(s_error_i),
    .owner_o(owner_o), .grant_o(grant_o), .busy_o(busy_o),
    .complete_o(complete_o), .blocked_o(blocked_o)
  );

  besm6_service_arbiter_flow_fv chk (
    .clk(clk), .rst(rst),
    .boot_active_i(boot_active_i),
    .m_boot_req_i(m_boot_req_i), .m_boot_ready_i(m_boot_ready_o),
    .m_wrap_req_i(m_wrap_req_i), .m_wrap_ready_i(m_wrap_ready_o),
    .m_ext_req_i(m_ext_req_i), .m_ext_ready_i(m_ext_ready_o),
    .s_req_o(s_req_o), .s_write_o(s_write_o), .s_addr_o(s_addr_o),
    .s_wdata_o(s_wdata_o), .s_be_o(s_be_o), .s_size_o(s_size_o),
    .s_ready_i(s_ready_i),
    .owner_o(owner_o), .grant_o(grant_o), .busy_o(busy_o),
    .complete_o(complete_o), .blocked_o(blocked_o)
  );

  // -------------------------------------------------------------------
  // Environment assumptions.
  // -------------------------------------------------------------------
  always_ff @(posedge clk) begin
    if (!rst && past_valid) begin
      // Level handshake: req is held until the matching ready pulse.
      if ($past(m_boot_req_i) && !$past(m_boot_ready_o))
        assume (m_boot_req_i);
      if ($past(m_wrap_req_i) && !$past(m_wrap_ready_o))
        assume (m_wrap_req_i);
      if ($past(m_ext_req_i) && !$past(m_ext_ready_o))
        assume (m_ext_req_i);

      if ($past(m_boot_req_i) && m_boot_req_i) begin
        assume (m_boot_write_i == $past(m_boot_write_i));
        assume (m_boot_addr_i  == $past(m_boot_addr_i));
        assume (m_boot_wdata_i == $past(m_boot_wdata_i));
        assume (m_boot_be_i    == $past(m_boot_be_i));
        assume (m_boot_size_i  == $past(m_boot_size_i));
      end
      if ($past(m_wrap_req_i) && m_wrap_req_i) begin
        assume (m_wrap_write_i == $past(m_wrap_write_i));
        assume (m_wrap_addr_i  == $past(m_wrap_addr_i));
        assume (m_wrap_wdata_i == $past(m_wrap_wdata_i));
        assume (m_wrap_be_i    == $past(m_wrap_be_i));
        assume (m_wrap_size_i  == $past(m_wrap_size_i));
      end
      if ($past(m_ext_req_i) && m_ext_req_i) begin
        assume (m_ext_write_i == $past(m_ext_write_i));
        assume (m_ext_addr_i  == $past(m_ext_addr_i));
        assume (m_ext_wdata_i == $past(m_ext_wdata_i));
        assume (m_ext_be_i    == $past(m_ext_be_i));
        assume (m_ext_size_i  == $past(m_ext_size_i));
      end

      // boot_active_i must not change in the middle of an active
      // transaction.  It may still be high across the whole boot phase.
      if ($past(busy_o) && busy_o)
        assume (boot_active_i == $past(boot_active_i));
    end
  end
endmodule

`endif  // BESM6_SERVICE_ARBITER_FV_TOP_SV
`default_nettype wire
