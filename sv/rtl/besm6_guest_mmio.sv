// besm6_guest_mmio -- bridge-side arbiter for guest/supervisor MMIO.
//
// The BESM-6 CPU has 15-bit fetch/operand addresses, so a normal load/store
// cannot name a 24-bit MMIO word address.  Guest MMIO is instead issued by the
// hosted wrapper's *77 service ABI (see besm6_xc_wrapper) as a system-bus
// transaction.  This block arbitrates that guest path together with the
// existing external ``sys_*`` CSR master onto the single besm6_periph_bridge
// slave port.
//
// Masters:
//   external   the existing sys_* CSR/MMIO agent (default priority)
//   guest      the *77 MMIO path from besm6_xc_wrapper
//
// Policy: the external agent keeps priority so existing CSR/test traffic is
// unchanged, but the guest path has a starvation escape: after waiting
// GUEST_STARVE_LIMIT cycles it is promoted for one transaction.  The guest is
// the only master once the external agent is idle, which is the normal
// post-boot case.
//
// Protocol: one outstanding transaction.  The selected payload is held stable
// on the bridge port until br_ready_i.  br_ready_i is a one-cycle completion
// pulse; br_rdata_i/br_error_i are valid with it.  After completion the master
// is blocked until it drops req, so a held request can never be accepted (or
// completed) twice.  A held request therefore cannot deadlock the other
// master.
//
// This block contains no CPU state, no address translation and no MMIO
// semantics; the bridge owns decoding and error responses.
`ifndef BESM6_GUEST_MMIO_SV
`define BESM6_GUEST_MMIO_SV

module besm6_guest_mmio #(
  // Cycles the guest path may wait before it is promoted ahead of the
  // external CSR agent.  Keep the value in 1..255.
  parameter int unsigned GUEST_STARVE_LIMIT = 8
) (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,

  // External sys_* CSR/MMIO master (kept under its historical port names so
  // the SoC top's existing direct wiring remains readable).
  input  logic        req_i,
  input  logic        write_i,
  input  logic [23:0] addr_i,
  input  logic [47:0] wdata_i,
  input  logic [5:0]  be_i,
  input  logic [1:0]  size_i,
  output logic        ready_o,
  output logic [47:0] rdata_o,
  output logic        error_o,

  // Guest/supervisor *77 MMIO master from the hosted wrapper.
  input  logic        guest_req_i,
  input  logic        guest_write_i,
  input  logic [23:0] guest_addr_i,
  input  logic [47:0] guest_wdata_i,
  input  logic [5:0]  guest_be_i,
  input  logic [1:0]  guest_size_i,
  output logic        guest_ready_o,
  output logic [47:0] guest_rdata_o,
  output logic        guest_error_o,

  // Single besm6_periph_bridge slave port.
  output logic        br_req_o,
  output logic        br_write_o,
  output logic [23:0] br_addr_o,
  output logic [47:0] br_wdata_o,
  output logic [5:0]  br_be_o,
  output logic [1:0]  br_size_o,
  input  logic        br_ready_i,
  input  logic [47:0] br_rdata_i,
  input  logic        br_error_i,

  // Ownership observation.
  output logic [1:0]  owner_o,
  output logic        busy_o,
  output logic [1:0]  grant_o
);
  localparam logic [1:0] SEL_NONE  = 2'd0;
  localparam logic [1:0] SEL_EXT   = 2'd1;
  localparam logic [1:0] SEL_GUEST = 2'd2;

  localparam logic [1:0] OWN_NONE  = 2'd0;
  localparam logic [1:0] OWN_EXT   = 2'd1;
  localparam logic [1:0] OWN_GUEST = 2'd2;

  localparam logic       MM_IDLE   = 1'b0;
  localparam logic       MM_ACTIVE = 1'b1;

  // Sized copy of the parameter for the 8-bit guest age counter.  The
  // parameter is documented as 1..255.
  localparam logic [7:0] GUEST_STARVE_LIMIT_8 = GUEST_STARVE_LIMIT[7:0];

  logic       state_q;
  logic [1:0] sel_c;
  logic [1:0] sel_q;

  logic       ext_ok, guest_ok;
  logic       ext_done_q, guest_done_q;
  logic [7:0] guest_age_q;

  logic       issue_fire;
  logic       complete;

  logic        q_write_q;
  logic [23:0] q_addr_q;
  logic [47:0] q_wdata_q;
  logic [5:0]  q_be_q;
  logic [1:0]  q_size_q;

  function automatic logic [1:0] owner_for(input logic [1:0] sel);
    case (sel)
      SEL_EXT:   owner_for = OWN_EXT;
      SEL_GUEST: owner_for = OWN_GUEST;
      default:   owner_for = OWN_NONE;
    endcase
  endfunction

  always_comb begin
    ext_ok   = req_i && !ext_done_q;
    guest_ok = guest_req_i && !guest_done_q;

    sel_c = SEL_NONE;
    if (ext_ok && !(guest_ok && (guest_age_q >= GUEST_STARVE_LIMIT_8)))
      sel_c = SEL_EXT;
    else if (guest_ok)
      sel_c = SEL_GUEST;
    else if (ext_ok)
      sel_c = SEL_EXT;
  end

  assign issue_fire = (state_q == MM_IDLE) && (sel_c != SEL_NONE);
  assign complete   = (state_q == MM_ACTIVE) && br_ready_i;

  assign busy_o  = (state_q == MM_ACTIVE);
  assign owner_o = (state_q == MM_ACTIVE) ? owner_for(sel_q) : OWN_NONE;
  assign grant_o = issue_fire ? sel_c : 2'd0;

  assign br_req_o   = (state_q == MM_ACTIVE);
  assign br_write_o = q_write_q;
  assign br_addr_o  = q_addr_q;
  assign br_wdata_o = q_wdata_q;
  assign br_be_o    = q_be_q;
  assign br_size_o  = q_size_q;

  assign ready_o       = complete && (sel_q == SEL_EXT);
  assign guest_ready_o = complete && (sel_q == SEL_GUEST);

  assign rdata_o       = br_rdata_i;
  assign guest_rdata_o = br_rdata_i;

  assign error_o       = ready_o       && br_error_i;
  assign guest_error_o = guest_ready_o && br_error_i;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state_q      <= MM_IDLE;
      sel_q        <= SEL_NONE;
      q_write_q    <= 1'b0;
      q_addr_q     <= 24'd0;
      q_wdata_q    <= 48'd0;
      q_be_q       <= 6'd0;
      q_size_q     <= 2'd0;
      ext_done_q   <= 1'b0;
      guest_done_q <= 1'b0;
      guest_age_q  <= 8'd0;
    end else if (clear_i) begin
      state_q      <= MM_IDLE;
      sel_q        <= SEL_NONE;
      q_write_q    <= 1'b0;
      q_addr_q     <= 24'd0;
      q_wdata_q    <= 48'd0;
      q_be_q       <= 6'd0;
      q_size_q     <= 2'd0;
      ext_done_q   <= 1'b0;
      guest_done_q <= 1'b0;
      guest_age_q  <= 8'd0;
    end else begin
      if (!req_i)
        ext_done_q <= 1'b0;
      else if (complete && (sel_q == SEL_EXT))
        ext_done_q <= 1'b1;

      if (!guest_req_i)
        guest_done_q <= 1'b0;
      else if (complete && (sel_q == SEL_GUEST))
        guest_done_q <= 1'b1;

      if (!guest_req_i || guest_done_q)
        guest_age_q <= 8'd0;
      else if (issue_fire && (sel_c == SEL_GUEST))
        guest_age_q <= 8'd0;
      else if (guest_age_q != 8'hFF)
        guest_age_q <= guest_age_q + 8'd1;

      case (state_q)
        MM_IDLE: begin
          if (issue_fire) begin
            state_q <= MM_ACTIVE;
            sel_q   <= sel_c;
            if (sel_c == SEL_EXT) begin
              q_write_q <= write_i;
              q_addr_q  <= addr_i;
              q_wdata_q <= wdata_i;
              q_be_q    <= be_i;
              q_size_q  <= size_i;
            end else begin
              q_write_q <= guest_write_i;
              q_addr_q  <= guest_addr_i;
              q_wdata_q <= guest_wdata_i;
              q_be_q    <= guest_be_i;
              q_size_q  <= guest_size_i;
            end
          end
        end

        MM_ACTIVE: begin
          if (br_ready_i) begin
            state_q <= MM_IDLE;
            sel_q   <= SEL_NONE;
          end
        end

        default: state_q <= MM_IDLE;
      endcase
    end
  end

endmodule

`endif  // BESM6_GUEST_MMIO_SV
