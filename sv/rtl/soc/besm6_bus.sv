// Single-outstanding SoC bus/arbiter for the BESM-6 SoC split.
//
// Masters are the CPU fetch port, the CPU data (operand) port and a
// service/DMA port.  They are merged onto one memory-controller master port
// (mc_*).  A refresh hook has the highest priority and is acknowledged with a
// one-cycle pulse; it still occupies the bus for one full transaction so that
// refresh and normal traffic can never overlap.
//
// Arbitration policy (highest first):
//   refresh > fetch > data > service/DMA
// Each normal master has a saturating age counter.  Once a master has waited
// STARVE_LIMIT cycles it is promoted ahead of younger masters (the oldest
// starved master wins, ties fall back to the fixed priority order).  This
// keeps a continuous fetch stream from locking out service/DMA traffic.
//
// Protocol contract for every master:
//   * assert req with stable write/addr/wdata/be/size until ready;
//   * ready is a one-cycle completion pulse (rdata/error are valid then);
//   * a request is never accepted twice: if req is still asserted after
//     ready, the bus blocks that master until req is dropped and re-raised.
// The fetch master is the one exception in practice: a taken branch can
// redirect the IF while its previous fetch is still in flight.  The bus
// compares the completed fetch address with the master's current address and
// drops the stale response (see fetch_ready_o below).
// The memory-controller port holds req and all payload stable while ready is
// low; it never re-issues a transaction.
//
// mc_src_o is an integration sideband that tells the top level which master
// owns the current memory transaction (0=refresh, 1=fetch, 2=data,
// 3=service/DMA) so that a single MC port can be routed to the controller's
// separate fetch and data ports.  It is stable for the whole transaction.
//
// This module models arbitration and handshakes only.  It does not implement
// DRAM timing, a page map or protection; those live in besm6_mem_controller
// and its hooks.
`ifndef BESM6_BUS_SV
`define BESM6_BUS_SV

module besm6_bus #(
  // Cycles a master may wait before it is promoted above younger masters.
  // The age counters are 8 bits, so keep this in 1..255.
  parameter int unsigned STARVE_LIMIT = 8
) (
  input  logic        clk,
  input  logic        rst,

  // Refresh hook: highest priority, no payload.
  input  logic        refresh_req_i,
  output logic        refresh_ack_o,

  // CPU instruction fetch master.
  input  logic        fetch_req_i,
  input  logic        fetch_write_i,
  input  logic [23:0] fetch_addr_i,
  input  logic [47:0] fetch_wdata_i,
  input  logic [5:0]  fetch_be_i,
  input  logic [1:0]  fetch_size_i,
  output logic        fetch_ready_o,
  output logic [47:0] fetch_rdata_o,
  output logic        fetch_error_o,

  // CPU operand data master.
  input  logic        data_req_i,
  input  logic        data_write_i,
  input  logic [23:0] data_addr_i,
  input  logic [47:0] data_wdata_i,
  input  logic [5:0]  data_be_i,
  input  logic [1:0]  data_size_i,
  output logic        data_ready_o,
  output logic [47:0] data_rdata_o,
  output logic        data_error_o,

  // Service / DMA master.
  input  logic        service_req_i,
  input  logic        service_write_i,
  input  logic [23:0] service_addr_i,
  input  logic [47:0] service_wdata_i,
  input  logic [5:0]  service_be_i,
  input  logic [1:0]  service_size_i,
  output logic        service_ready_o,
  output logic [47:0] service_rdata_o,
  output logic        service_error_o,

  // Memory-controller master port (single outstanding).
  output logic        mc_req_o,
  output logic        mc_write_o,
  output logic [23:0] mc_addr_o,
  output logic [47:0] mc_wdata_o,
  output logic [5:0]  mc_be_o,
  output logic [1:0]  mc_size_o,
  output logic [1:0]  mc_src_o,
  input  logic        mc_ready_i,
  input  logic [47:0] mc_rdata_i,
  input  logic        mc_error_i
);
  localparam logic [2:0] SEL_NONE    = 3'd0;
  localparam logic [2:0] SEL_REFRESH = 3'd1;
  localparam logic [2:0] SEL_FETCH   = 3'd2;
  localparam logic [2:0] SEL_DATA    = 3'd3;
  localparam logic [2:0] SEL_SERVICE = 3'd4;

  localparam logic [1:0] SRC_REFRESH = 2'd0;
  localparam logic [1:0] SRC_FETCH   = 2'd1;
  localparam logic [1:0] SRC_DATA    = 2'd2;
  localparam logic [1:0] SRC_SERVICE = 2'd3;

  localparam logic [1:0] ST_IDLE   = 2'd0;
  localparam logic [1:0] ST_ACTIVE = 2'd1;

  // Sized copy of the parameter for the 8-bit age counters.  STARVE_LIMIT is
  // documented as 1..255, so the low byte is the complete intended value.
  localparam logic [7:0] STARVE_LIMIT_8 = STARVE_LIMIT[7:0];

  logic [1:0] state;
  logic [2:0] sel;
  logic [2:0] sel_q;

  logic fetch_ok, data_ok, service_ok;
  logic [7:0] fetch_age, data_age, service_age;
  logic       fetch_done_q, data_done_q, service_done_q;
  logic       refresh_done_q;

  logic        q_write;
  logic [23:0] q_addr;
  logic [47:0] q_wdata;
  logic [5:0]  q_be;
  logic [1:0]  q_size;

  logic issue_fire;
  logic complete;

  // ---------------------------------------------------------------------
  // Arbitration.  sel is combinational and only consumed in ST_IDLE.
  // ---------------------------------------------------------------------
  always_comb begin
    fetch_ok   = fetch_req_i   && !fetch_done_q;
    data_ok    = data_req_i    && !data_done_q;
    service_ok = service_req_i && !service_done_q;

    sel = SEL_NONE;
    if (refresh_req_i && !refresh_done_q) begin
      sel = SEL_REFRESH;
    end else if (fetch_ok || data_ok || service_ok) begin
      if ((fetch_age < STARVE_LIMIT_8) && (data_age < STARVE_LIMIT_8) &&
          (service_age < STARVE_LIMIT_8)) begin
        // No master has waited too long: fixed priority.
        if (fetch_ok)        sel = SEL_FETCH;
        else if (data_ok)    sel = SEL_DATA;
        else                 sel = SEL_SERVICE;
      end else begin
        // Oldest starved master wins; ties use the fixed priority order.
        if (fetch_ok && (fetch_age >= STARVE_LIMIT_8) &&
            (fetch_age >= data_age) && (fetch_age >= service_age))
          sel = SEL_FETCH;
        else if (data_ok && (data_age >= STARVE_LIMIT_8) &&
                 (data_age >= service_age))
          sel = SEL_DATA;
        else if (service_ok && (service_age >= STARVE_LIMIT_8))
          sel = SEL_SERVICE;
        else if (fetch_ok)
          sel = SEL_FETCH;
        else if (data_ok)
          sel = SEL_DATA;
        else
          sel = SEL_SERVICE;
      end
    end
  end

  assign issue_fire = (state == ST_IDLE) && (sel != SEL_NONE);
  assign complete   = (state == ST_ACTIVE) && mc_ready_i;

  // ---------------------------------------------------------------------
  // Slave port: held stable for the whole transaction.
  // ---------------------------------------------------------------------
  assign mc_req_o   = (state == ST_ACTIVE);
  assign mc_write_o = q_write;
  assign mc_addr_o  = q_addr;
  assign mc_wdata_o = q_wdata;
  assign mc_be_o    = q_be;
  assign mc_size_o  = q_size;
  assign mc_src_o   = (sel_q == SEL_FETCH)   ? SRC_FETCH   :
                      (sel_q == SEL_DATA)    ? SRC_DATA    :
                      (sel_q == SEL_SERVICE) ? SRC_SERVICE : SRC_REFRESH;

  // Completion pulses; rdata/error are valid together with ready.
  //
  // A fetch master may redirect while its previous fetch is still in the
  // pipeline (the IF changes PC on a taken branch).  The bus holds the issued
  // address in q_addr, so a response is only valid for the master when the
  // master is still requesting that same address.  Otherwise the response
  // belongs to the abandoned fetch and must be dropped: do not pulse ready and
  // do not set fetch_done_q, so the new request can be issued immediately.
  // A well-behaved master that holds req/addr stable is unaffected.
  wire fetch_addr_match = (fetch_addr_i == q_addr);
  wire fetch_drop       = complete && (sel_q == SEL_FETCH) &&
                          (!fetch_req_i || !fetch_addr_match);

  assign fetch_ready_o   = complete && (sel_q == SEL_FETCH) &&
                           fetch_req_i && fetch_addr_match;
  assign data_ready_o    = complete && (sel_q == SEL_DATA);
  assign service_ready_o = complete && (sel_q == SEL_SERVICE);
  assign refresh_ack_o   = complete && (sel_q == SEL_REFRESH);

  assign fetch_rdata_o   = mc_rdata_i;
  assign data_rdata_o    = mc_rdata_i;
  assign service_rdata_o = mc_rdata_i;

  assign fetch_error_o   = fetch_ready_o && mc_error_i;
  assign data_error_o    = data_ready_o && mc_error_i;
  assign service_error_o = service_ready_o && mc_error_i;

  // ---------------------------------------------------------------------
  // Ages, duplicate-request latches and the two-state transaction FSM.
  // ---------------------------------------------------------------------
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state          <= ST_IDLE;
      sel_q          <= SEL_NONE;
      q_write        <= 1'b0;
      q_addr         <= 24'd0;
      q_wdata        <= 48'd0;
      q_be           <= 6'd0;
      q_size         <= 2'd0;
      fetch_done_q   <= 1'b0;
      data_done_q    <= 1'b0;
      service_done_q <= 1'b0;
      refresh_done_q <= 1'b0;
      fetch_age      <= 8'd0;
      data_age       <= 8'd0;
      service_age    <= 8'd0;
    end else begin
      // "No re-issue": a master is blocked after completion until it drops
      // its request, so a stuck req cannot start a second transaction.
      // A fetch response whose address no longer matches the master is a
      // dropped stale response; it must not arm the no-reissue latch.
      if (!fetch_req_i || fetch_drop)
        fetch_done_q <= 1'b0;
      else if (complete && (sel_q == SEL_FETCH))
        fetch_done_q <= 1'b1;

      if (!data_req_i)
        data_done_q <= 1'b0;
      else if (complete && (sel_q == SEL_DATA))
        data_done_q <= 1'b1;

      if (!service_req_i)
        service_done_q <= 1'b0;
      else if (complete && (sel_q == SEL_SERVICE))
        service_done_q <= 1'b1;

      // A held refresh level performs one cycle per assertion, like the
      // masters' no-re-issue rule.
      if (!refresh_req_i)
        refresh_done_q <= 1'b0;
      else if (complete && (sel_q == SEL_REFRESH))
        refresh_done_q <= 1'b1;

      // Saturating starvation counters: waiting cycles since last grant.
      if (!fetch_req_i)
        fetch_age <= 8'd0;
      else if (issue_fire && (sel == SEL_FETCH))
        fetch_age <= 8'd0;
      else if (fetch_age != 8'hFF)
        fetch_age <= fetch_age + 8'd1;

      if (!data_req_i)
        data_age <= 8'd0;
      else if (issue_fire && (sel == SEL_DATA))
        data_age <= 8'd0;
      else if (data_age != 8'hFF)
        data_age <= data_age + 8'd1;

      if (!service_req_i)
        service_age <= 8'd0;
      else if (issue_fire && (sel == SEL_SERVICE))
        service_age <= 8'd0;
      else if (service_age != 8'hFF)
        service_age <= service_age + 8'd1;

      case (state)
        ST_IDLE: begin
          if (issue_fire) begin
            state <= ST_ACTIVE;
            sel_q <= sel;
            if (sel == SEL_FETCH) begin
              q_write <= fetch_write_i;
              q_addr  <= fetch_addr_i;
              q_wdata <= fetch_wdata_i;
              q_be    <= fetch_be_i;
              q_size  <= fetch_size_i;
            end else if (sel == SEL_DATA) begin
              q_write <= data_write_i;
              q_addr  <= data_addr_i;
              q_wdata <= data_wdata_i;
              q_be    <= data_be_i;
              q_size  <= data_size_i;
            end else if (sel == SEL_SERVICE) begin
              q_write <= service_write_i;
              q_addr  <= service_addr_i;
              q_wdata <= service_wdata_i;
              q_be    <= service_be_i;
              q_size  <= service_size_i;
            end else begin
              // Refresh cycle: a benign idle read, no payload.
              q_write <= 1'b0;
              q_addr  <= 24'd0;
              q_wdata <= 48'd0;
              q_be    <= 6'd0;
              q_size  <= 2'd0;
            end
          end
        end
        ST_ACTIVE: begin
          if (mc_ready_i) begin
            state <= ST_IDLE;
            sel_q <= SEL_NONE;
          end
        end
        default: state <= ST_IDLE;
      endcase
    end
  end
endmodule

`endif  // BESM6_BUS_SV
