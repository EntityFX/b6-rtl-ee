// Minimal formal wrapper for besm6_bus.
//
// The environment is unconstrained except for the documented master
// contract:
//   * while a master keeps req high across a clock edge, its write/addr/
//     wdata/be/size payload is held stable (this covers both "stable until
//     ready" and the post-ready held/blocked case, where a change would be
//     ignored but is not a legal new request);
//   * a new request can therefore only appear after req has been low for at
//     least one sampled edge; the bus's own done latch enforces the rest.
// There is no liveness assumption on mc_ready_i: only safety is proven here.
//
// Reset is generated locally: reset_cnt is initialised to 0 and counts to 7,
// so rst is high for the first seven sampled edges and low afterwards.  The
// property checker is gated on !rst and on a past_valid sample so it starts
// on a fully reset design.
`default_nettype none
`ifndef BESM6_BUS_FV_TOP_SV
`define BESM6_BUS_FV_TOP_SV

module besm6_bus_fv_top (
  input logic        clk,

  // Refresh hook.
  input logic        refresh_req_i,

  // Fetch master stimulus.
  input logic        fetch_req_i,
  input logic        fetch_write_i,
  input logic [23:0] fetch_addr_i,
  input logic [47:0] fetch_wdata_i,
  input logic [5:0]  fetch_be_i,
  input logic [1:0]  fetch_size_i,

  // Data master stimulus.
  input logic        data_req_i,
  input logic        data_write_i,
  input logic [23:0] data_addr_i,
  input logic [47:0] data_wdata_i,
  input logic [5:0]  data_be_i,
  input logic [1:0]  data_size_i,

  // Service master stimulus.
  input logic        service_req_i,
  input logic        service_write_i,
  input logic [23:0] service_addr_i,
  input logic [47:0] service_wdata_i,
  input logic [5:0]  service_be_i,
  input logic [1:0]  service_size_i,

  // Memory-controller response stimulus.
  input logic        mc_ready_i,
  input logic [47:0] mc_rdata_i,
  input logic        mc_error_i
);
  logic [3:0] reset_cnt;
  logic       rst;
  logic       past_valid;

  // Reset generator.  The initial value plus the saturating count give a
  // deterministic reset window in every formal engine.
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
  logic        refresh_ack_o;
  logic        fetch_ready_o, fetch_error_o;
  logic [47:0] fetch_rdata_o;
  logic        data_ready_o, data_error_o;
  logic [47:0] data_rdata_o;
  logic        service_ready_o, service_error_o;
  logic [47:0] service_rdata_o;
  logic        mc_req_o, mc_write_o;
  logic [23:0] mc_addr_o;
  logic [47:0] mc_wdata_o;
  logic [5:0]  mc_be_o;
  logic [1:0]  mc_size_o, mc_src_o;

  besm6_bus dut (
    .clk(clk), .rst(rst),
    .refresh_req_i(refresh_req_i), .refresh_ack_o(refresh_ack_o),
    .fetch_req_i(fetch_req_i), .fetch_write_i(fetch_write_i),
    .fetch_addr_i(fetch_addr_i), .fetch_wdata_i(fetch_wdata_i),
    .fetch_be_i(fetch_be_i), .fetch_size_i(fetch_size_i),
    .fetch_ready_o(fetch_ready_o), .fetch_rdata_o(fetch_rdata_o),
    .fetch_error_o(fetch_error_o),
    .data_req_i(data_req_i), .data_write_i(data_write_i),
    .data_addr_i(data_addr_i), .data_wdata_i(data_wdata_i),
    .data_be_i(data_be_i), .data_size_i(data_size_i),
    .data_ready_o(data_ready_o), .data_rdata_o(data_rdata_o),
    .data_error_o(data_error_o),
    .service_req_i(service_req_i), .service_write_i(service_write_i),
    .service_addr_i(service_addr_i), .service_wdata_i(service_wdata_i),
    .service_be_i(service_be_i), .service_size_i(service_size_i),
    .service_ready_o(service_ready_o), .service_rdata_o(service_rdata_o),
    .service_error_o(service_error_o),
    .mc_req_o(mc_req_o), .mc_write_o(mc_write_o), .mc_addr_o(mc_addr_o),
    .mc_wdata_o(mc_wdata_o), .mc_be_o(mc_be_o), .mc_size_o(mc_size_o),
    .mc_src_o(mc_src_o), .mc_ready_i(mc_ready_i),
    .mc_rdata_i(mc_rdata_i), .mc_error_i(mc_error_i)
  );

  besm6_bus_flow_fv chk (
    .clk(clk), .rst(rst),
    .refresh_req_i(refresh_req_i), .refresh_ack_i(refresh_ack_o),
    .fetch_req_i(fetch_req_i), .fetch_ready_i(fetch_ready_o),
    .fetch_error_i(fetch_error_o),
    .data_req_i(data_req_i), .data_ready_i(data_ready_o),
    .data_error_i(data_error_o),
    .service_req_i(service_req_i), .service_ready_i(service_ready_o),
    .service_error_i(service_error_o),
    .mc_req_i(mc_req_o), .mc_write_i(mc_write_o), .mc_addr_i(mc_addr_o),
    .mc_wdata_i(mc_wdata_o), .mc_be_i(mc_be_o), .mc_size_i(mc_size_o),
    .mc_src_i(mc_src_o), .mc_ready_i(mc_ready_i), .mc_error_i(mc_error_i)
  );

  // -------------------------------------------------------------------
  // Environment assumptions: stable request payload while req stays high,
  // and req held high until the cycle in which the matching ready pulse is
  // returned (the documented level-handshake contract).  A master may drop
  // req in the cycle after ready, which gives the one-low-cycle gap before a
  // new request; a held req stays blocked by the DUT's done latch.
  // -------------------------------------------------------------------
  always_ff @(posedge clk) begin
    if (!rst && past_valid) begin
      if ($past(fetch_req_i) && !$past(fetch_ready_o))
        assume (fetch_req_i);
      if ($past(data_req_i) && !$past(data_ready_o))
        assume (data_req_i);
      if ($past(service_req_i) && !$past(service_ready_o))
        assume (service_req_i);
      if ($past(refresh_req_i) && !$past(refresh_ack_o))
        assume (refresh_req_i);

      if ($past(fetch_req_i) && fetch_req_i) begin
        assume (fetch_write_i == $past(fetch_write_i));
        assume (fetch_addr_i  == $past(fetch_addr_i));
        assume (fetch_wdata_i == $past(fetch_wdata_i));
        assume (fetch_be_i    == $past(fetch_be_i));
        assume (fetch_size_i  == $past(fetch_size_i));
      end
      if ($past(data_req_i) && data_req_i) begin
        assume (data_write_i == $past(data_write_i));
        assume (data_addr_i  == $past(data_addr_i));
        assume (data_wdata_i == $past(data_wdata_i));
        assume (data_be_i    == $past(data_be_i));
        assume (data_size_i  == $past(data_size_i));
      end
      if ($past(service_req_i) && service_req_i) begin
        assume (service_write_i == $past(service_write_i));
        assume (service_addr_i  == $past(service_addr_i));
        assume (service_wdata_i == $past(service_wdata_i));
        assume (service_be_i    == $past(service_be_i));
        assume (service_size_i  == $past(service_size_i));
      end
    end
  end
endmodule

`endif  // BESM6_BUS_FV_TOP_SV
`default_nettype wire
