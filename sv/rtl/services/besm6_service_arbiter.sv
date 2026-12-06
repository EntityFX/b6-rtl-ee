// besm6_service_arbiter -- one-outstanding service-bus arbiter for the BESM-6
// SoC.
//
// Three masters share the single service port of besm6_bus:
//
//   master 0  besm6_boot_copy   cold-boot ROM copy (highest during boot)
//   master 1  besm6_xc_wrapper  hosted service memory traffic
//   master 2  external DMA/service engine (ext_service_* on the SoC top)
//
// ---------------------------------------------------------------------------
// Arbitration policy (highest first)
// ---------------------------------------------------------------------------
//   boot_active_i == 1 : only master 0 is eligible.  The other masters are
//                        held off even when the copy engine has no request
//                        yet, so a late external request can never interleave
//                        with the 21-word bootstrap stream.
//   boot_active_i == 0 : master 0 still wins if it somehow requests (the copy
//                        engine is normally idle after boot), then master 1
//                        (wrapper) wins over master 2 (external DMA).
//                        Starvation escape: once the external master has
//                        waited STARVE_LIMIT consecutive cycles it is promoted
//                        ahead of the wrapper for one transaction.
//
// The age counter is saturating.  A master that is blocked by its completion
// latch (see below) does not accumulate age.  The escape only changes which
// master is granted; ownership is still explicit and one transaction is still
// outstanding at a time.
//
// ---------------------------------------------------------------------------
// Protocol contract
// ---------------------------------------------------------------------------
// Every master uses the same level handshake as besm6_bus:
//
//   * assert req with stable write/addr/wdata/be/size until ready;
//   * ready_o is a one-cycle completion pulse, rdata_o/error_o are valid in
//     that cycle;
//   * after a completion the arbiter blocks that master until it drops req,
//     so a held request is never accepted twice (no duplicate completion);
//   * while a transaction is active the selected payload is latched into q_*
//     and held stable on the slave port until s_ready_i.
//
// The arbiter never issues a second transaction while s_req_o is high, so it
// also cannot deadlock behind a master that keeps req asserted.
//
// Observability:
//   owner_o    one of OWN_* while busy (stable for the whole transaction)
//   grant_o    one-hot {ext,wrap,boot} pulse in the grant cycle
//   complete_o one-cycle slave completion pulse
//   blocked_o  {ext,wrap,boot} completion latches (held request blocked)
//
// This module models ownership and arbitration only.  It contains no CPU or
// service semantics and is fully synthesizable.
`ifndef BESM6_SERVICE_ARBITER_SV
`define BESM6_SERVICE_ARBITER_SV

module besm6_service_arbiter #(
  // Cycles a lower-priority master may wait before it is promoted.  Keep the
  // value in 1..255 because the age counters are 8 bits wide.
  parameter int unsigned STARVE_LIMIT = 8
) (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,

  // Boot ownership: while high only the boot-copy master may use the bus.
  input  logic        boot_active_i,

  // Master 0: cold-boot copy.
  input  logic        m_boot_req_i,
  input  logic        m_boot_write_i,
  input  logic [23:0] m_boot_addr_i,
  input  logic [47:0] m_boot_wdata_i,
  input  logic [5:0]  m_boot_be_i,
  input  logic [1:0]  m_boot_size_i,
  output logic        m_boot_ready_o,
  output logic [47:0] m_boot_rdata_o,
  output logic        m_boot_error_o,

  // Master 1: hosted wrapper service memory.
  input  logic        m_wrap_req_i,
  input  logic        m_wrap_write_i,
  input  logic [23:0] m_wrap_addr_i,
  input  logic [47:0] m_wrap_wdata_i,
  input  logic [5:0]  m_wrap_be_i,
  input  logic [1:0]  m_wrap_size_i,
  output logic        m_wrap_ready_o,
  output logic [47:0] m_wrap_rdata_o,
  output logic        m_wrap_error_o,

  // Master 2: external DMA / service engine.
  input  logic        m_ext_req_i,
  input  logic        m_ext_write_i,
  input  logic [23:0] m_ext_addr_i,
  input  logic [47:0] m_ext_wdata_i,
  input  logic [5:0]  m_ext_be_i,
  input  logic [1:0]  m_ext_size_i,
  output logic        m_ext_ready_o,
  output logic [47:0] m_ext_rdata_o,
  output logic        m_ext_error_o,

  // Single service-bus slave port.
  output logic        s_req_o,
  output logic        s_write_o,
  output logic [23:0] s_addr_o,
  output logic [47:0] s_wdata_o,
  output logic [5:0]  s_be_o,
  output logic [1:0]  s_size_o,
  input  logic        s_ready_i,
  input  logic [47:0] s_rdata_i,
  input  logic        s_error_i,

  // Ownership / status observation.
  output logic [1:0]  owner_o,
  output logic [2:0]  grant_o,
  output logic        busy_o,
  output logic        complete_o,
  output logic [2:0]  blocked_o
);
  localparam logic [2:0] SEL_NONE = 3'd0;
  localparam logic [2:0] SEL_BOOT = 3'd1;
  localparam logic [2:0] SEL_WRAP = 3'd2;
  localparam logic [2:0] SEL_EXT  = 3'd3;

  localparam logic [1:0] OWN_NONE = 2'd0;
  localparam logic [1:0] OWN_BOOT = 2'd1;
  localparam logic [1:0] OWN_WRAP = 2'd2;
  localparam logic [1:0] OWN_EXT  = 2'd3;

  localparam logic       ARB_IDLE   = 1'b0;
  localparam logic       ARB_ACTIVE = 1'b1;

  // Sized copy of the parameter for the 8-bit age counters.  The parameter is
  // documented as 1..255.
  localparam logic [7:0] STARVE_LIMIT_8 = STARVE_LIMIT[7:0];

  logic       state_q;
  logic [2:0] sel_c;
  logic [2:0] sel_q;

  logic       boot_ok, wrap_ok, ext_ok;
  logic       boot_done_q, wrap_done_q, ext_done_q;
  logic [7:0] boot_age_q, wrap_age_q, ext_age_q;

  logic       issue_fire;
  logic       complete;

  logic        q_write_q;
  logic [23:0] q_addr_q;
  logic [47:0] q_wdata_q;
  logic [5:0]  q_be_q;
  logic [1:0]  q_size_q;

  function automatic logic [1:0] owner_for(input logic [2:0] sel);
    case (sel)
      SEL_BOOT: owner_for = OWN_BOOT;
      SEL_WRAP: owner_for = OWN_WRAP;
      SEL_EXT:  owner_for = OWN_EXT;
      default:  owner_for = OWN_NONE;
    endcase
  endfunction

  // -------------------------------------------------------------------------
  // Selection.  Only consumed in ARB_IDLE.
  // -------------------------------------------------------------------------
  always_comb begin
    boot_ok = m_boot_req_i && !boot_done_q;
    wrap_ok = m_wrap_req_i && !wrap_done_q;
    ext_ok  = m_ext_req_i  && !ext_done_q;

    sel_c = SEL_NONE;

    if (boot_active_i) begin
      // Cold boot: the copy engine owns the service bus.  Nothing else may
      // interleave even while the copy engine is waiting for its next word.
      if (boot_ok)
        sel_c = SEL_BOOT;
    end else if (boot_ok) begin
      // A late boot-copy request still has the highest static priority.
      sel_c = SEL_BOOT;
    end else if (wrap_ok && !(ext_ok && (ext_age_q >= STARVE_LIMIT_8))) begin
      // Hosted wrapper has static priority over external DMA.
      sel_c = SEL_WRAP;
    end else if (ext_ok) begin
      // Either the wrapper is idle/blocked or the external master has waited
      // long enough to escape starvation.
      sel_c = SEL_EXT;
    end else if (wrap_ok) begin
      sel_c = SEL_WRAP;
    end
  end

  assign issue_fire = (state_q == ARB_IDLE) && (sel_c != SEL_NONE);
  assign complete   = (state_q == ARB_ACTIVE) && s_ready_i;

  assign busy_o     = (state_q == ARB_ACTIVE);
  assign complete_o = complete;
  assign grant_o    = !issue_fire ? 3'b000 :
                      (sel_c == SEL_BOOT) ? 3'b001 :
                      (sel_c == SEL_WRAP) ? 3'b010 :
                      (sel_c == SEL_EXT)  ? 3'b100 : 3'b000;
  assign owner_o    = (state_q == ARB_ACTIVE) ? owner_for(sel_q) : OWN_NONE;
  assign blocked_o  = {ext_done_q, wrap_done_q, boot_done_q};

  // -------------------------------------------------------------------------
  // Held slave payload.
  // -------------------------------------------------------------------------
  assign s_req_o   = (state_q == ARB_ACTIVE);
  assign s_write_o = q_write_q;
  assign s_addr_o  = q_addr_q;
  assign s_wdata_o = q_wdata_q;
  assign s_be_o    = q_be_q;
  assign s_size_o  = q_size_q;

  // Completion routing.  rdata/error are only meaningful with ready.
  assign m_boot_ready_o = complete && (sel_q == SEL_BOOT);
  assign m_wrap_ready_o = complete && (sel_q == SEL_WRAP);
  assign m_ext_ready_o  = complete && (sel_q == SEL_EXT);

  assign m_boot_rdata_o = s_rdata_i;
  assign m_wrap_rdata_o = s_rdata_i;
  assign m_ext_rdata_o  = s_rdata_i;

  assign m_boot_error_o = m_boot_ready_o && s_error_i;
  assign m_wrap_error_o = m_wrap_ready_o && s_error_i;
  assign m_ext_error_o  = m_ext_ready_o  && s_error_i;

  // -------------------------------------------------------------------------
  // Age counters, no-duplicate latches and the one-outstanding FSM.
  // -------------------------------------------------------------------------
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state_q     <= ARB_IDLE;
      sel_q       <= SEL_NONE;
      q_write_q   <= 1'b0;
      q_addr_q    <= 24'd0;
      q_wdata_q   <= 48'd0;
      q_be_q      <= 6'd0;
      q_size_q    <= 2'd0;
      boot_done_q <= 1'b0;
      wrap_done_q <= 1'b0;
      ext_done_q  <= 1'b0;
      boot_age_q  <= 8'd0;
      wrap_age_q  <= 8'd0;
      ext_age_q   <= 8'd0;
    end else if (clear_i) begin
      state_q     <= ARB_IDLE;
      sel_q       <= SEL_NONE;
      q_write_q   <= 1'b0;
      q_addr_q    <= 24'd0;
      q_wdata_q   <= 48'd0;
      q_be_q      <= 6'd0;
      q_size_q    <= 2'd0;
      boot_done_q <= 1'b0;
      wrap_done_q <= 1'b0;
      ext_done_q  <= 1'b0;
      boot_age_q  <= 8'd0;
      wrap_age_q  <= 8'd0;
      ext_age_q   <= 8'd0;
    end else begin
      // A master is blocked after completion until it drops its request.
      if (!m_boot_req_i)
        boot_done_q <= 1'b0;
      else if (complete && (sel_q == SEL_BOOT))
        boot_done_q <= 1'b1;

      if (!m_wrap_req_i)
        wrap_done_q <= 1'b0;
      else if (complete && (sel_q == SEL_WRAP))
        wrap_done_q <= 1'b1;

      if (!m_ext_req_i)
        ext_done_q <= 1'b0;
      else if (complete && (sel_q == SEL_EXT))
        ext_done_q <= 1'b1;

      // Saturating wait counters.  Blocked masters do not keep ageing, so a
      // held request cannot force a permanent promotion.
      if (!m_boot_req_i || boot_done_q)
        boot_age_q <= 8'd0;
      else if (issue_fire && (sel_c == SEL_BOOT))
        boot_age_q <= 8'd0;
      else if (boot_age_q != 8'hFF)
        boot_age_q <= boot_age_q + 8'd1;

      if (!m_wrap_req_i || wrap_done_q)
        wrap_age_q <= 8'd0;
      else if (issue_fire && (sel_c == SEL_WRAP))
        wrap_age_q <= 8'd0;
      else if (wrap_age_q != 8'hFF)
        wrap_age_q <= wrap_age_q + 8'd1;

      if (!m_ext_req_i || ext_done_q)
        ext_age_q <= 8'd0;
      else if (issue_fire && (sel_c == SEL_EXT))
        ext_age_q <= 8'd0;
      else if (ext_age_q != 8'hFF)
        ext_age_q <= ext_age_q + 8'd1;

      case (state_q)
        ARB_IDLE: begin
          if (issue_fire) begin
            state_q <= ARB_ACTIVE;
            sel_q   <= sel_c;
            case (sel_c)
              SEL_BOOT: begin
                q_write_q <= m_boot_write_i;
                q_addr_q  <= m_boot_addr_i;
                q_wdata_q <= m_boot_wdata_i;
                q_be_q    <= m_boot_be_i;
                q_size_q  <= m_boot_size_i;
              end
              SEL_WRAP: begin
                q_write_q <= m_wrap_write_i;
                q_addr_q  <= m_wrap_addr_i;
                q_wdata_q <= m_wrap_wdata_i;
                q_be_q    <= m_wrap_be_i;
                q_size_q  <= m_wrap_size_i;
              end
              SEL_EXT: begin
                q_write_q <= m_ext_write_i;
                q_addr_q  <= m_ext_addr_i;
                q_wdata_q <= m_ext_wdata_i;
                q_be_q    <= m_ext_be_i;
                q_size_q  <= m_ext_size_i;
              end
              default: begin
                q_write_q <= 1'b0;
                q_addr_q  <= 24'd0;
                q_wdata_q <= 48'd0;
                q_be_q    <= 6'd0;
                q_size_q  <= 2'd0;
              end
            endcase
          end
        end

        ARB_ACTIVE: begin
          if (s_ready_i) begin
            state_q <= ARB_IDLE;
            sel_q   <= SEL_NONE;
          end
        end

        default: state_q <= ARB_IDLE;
      endcase
    end
  end

endmodule

`endif  // BESM6_SERVICE_ARBITER_SV
